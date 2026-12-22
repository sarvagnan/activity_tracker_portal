"""Acceptance tests for `refresh-summary-state@1`.

Requirement numbers refer to `packs/refresh-summary-state-1.spec.md`. Every store is a
real temporary Operational Store. Synthetic `projection/v1` records are archived, indexed
with the published envelope decoder, reconciled, and processed by the published units, so
derivations read real Canonical Revisions. A few outcomes are hand-written where no real
record can give the shape a test needs.

Expected days are literal dates. Expected summaries come from calling the published derive
unit on the record type's whole history, converted here independently of the unit, and from
literal values. Faults come from delegating stores, from stand-ins for a derive module's
functions, and from a second store handle. "Writes nothing" compares the whole database.
Every time comes from a test clock.
"""

from __future__ import annotations

import dataclasses
import hashlib
import inspect
import json
import logging
import random
import re
import sqlite3
import tempfile
import time
import unittest
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch

from activity_tracker_portal import (
    derive_daily_steps,
    derive_heart_rate_summary,
    derive_sleep_summary,
    derive_weight_series,
    ingress,
    summary_contract,
)
from activity_tracker_portal import worker as worker_module
from activity_tracker_portal.execute_processing_job import (
    PROCESSOR_VERSIONS,
    execute_processing_job,
    make_job_handler,
)
from activity_tracker_portal.interpret_source_projection import Quarantine, decode_envelope
from activity_tracker_portal.operational_store import (
    BatchItem,
    EvidenceAcknowledgement,
    IngestBatchRecord,
    ItemPosition,
    MessageHeader,
    OperationalStore,
    OriginKey,
    OutcomeEntry,
    ProjectionEntry,
    RefreshLease,
    RetractionEntry,
    RevisionEntry,
    SourceKey,
    StoredSummary,
    StoreRefusal,
    StoreRetryable,
    SummaryKey,
    SummaryRefreshJob,
    SummaryTarget,
    open_store,
)
from activity_tracker_portal.reconcile_source_record import reconcile
from activity_tracker_portal.refresh_summary_state import (
    DERIVATIONS,
    REFRESH_ATTEMPTS,
    RefreshResult,
    RequestResult,
    RetryPolicy,
    execute_summary_refresh,
    make_refresh_handler,
    make_refresh_requester,
    request_refreshes,
)

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = json.loads(
    (ROOT / "governance/scopes/refresh-summary-state.1.json").read_text(encoding="utf-8")
)
EFFECTS = json.loads(
    (ROOT / "packs/refresh-summary-state-1.effects.json").read_text(encoding="utf-8")
)
SCOPE_MAP = (ROOT / "docs/governance/scope-map.md").read_text(encoding="utf-8")
VECTORS = {
    vector["name"]: vector["bytes"]
    for vector in json.loads(
        (ROOT / "projection/v1/vectors/positive.json").read_text(encoding="utf-8")
    )["vectors"]
}

T0 = datetime(2026, 12, 22, 9, 0, 0, 123456, tzinfo=UTC)
NAIVE = datetime(2026, 12, 23, 9, 0)
IST = timezone(timedelta(hours=5, minutes=30))
RESERVE = 1_000_000
PLENTY = 10**12
LEASE = 3600
INSTALLATION = "0f8fad5b-d9cb-469f-a165-70867728950e"
CYCLE = "e3b0c442-98fc-4c14-9afb-f4c8996fb924"
CHANGES = "5d41402a-bc4b-4a76-b971-9d911017c592"
OWNER = "synthetic-refresh-worker-1"
OTHER_OWNER = "synthetic-refresh-worker-2"
HEALTH_MARKER = "synthetic-health-marker"
IDENTITY_MARKER = "synthetic-identity-marker"
ORIGIN_MARKER = "synthetic-origin-marker"
A = f"org.example.{ORIGIN_MARKER}.a"
B = f"org.example.{ORIGIN_MARKER}.b"
HC = "health-connect"
OA, OB = OriginKey(HC, A), OriginKey(HC, B)
STEPS, HEART, SLEEP, WEIGHT = "daily-steps", "heart-rate-summary", "sleep-summary", "weight-series"
TYPES = {STEPS: "steps", HEART: "heart-rate", SLEEP: "sleep-session", WEIGHT: "weight"}
MODULES: dict[str, Any] = {
    STEPS: derive_daily_steps,
    HEART: derive_heart_rate_summary,
    SLEEP: derive_sleep_summary,
    WEIGHT: derive_weight_series,
}
FUNCTIONS = {
    STEPS: "derive_daily_steps",
    HEART: "derive_heart_rate_summary",
    SLEEP: "derive_sleep_summary",
    WEIGHT: "derive_weight_series",
}
FAILURE_CLASSES: dict[str, Any] = {
    STEPS: derive_daily_steps.DailyStepsFailure,
    HEART: derive_heart_rate_summary.HeartRateSummaryFailure,
    SLEEP: derive_sleep_summary.SleepSummaryFailure,
    WEIGHT: derive_weight_series.WeightSeriesFailure,
}
VERSIONS = {record_type: PROCESSOR_VERSIONS[record_type] for record_type in TYPES.values()}
WRITES = {"request_summary_refresh", "complete_summary_refresh", "fail_summary_refresh"}
DISPOSITIONS = {
    "summary-stored",
    "superseded",
    "retry-scheduled",
    "job-failed",
    "already-recorded",
    "lease-lost",
}
Z = "+00:00"
# An eastward crossing of the date line: the record starts on the 11th and ends on the 10th.
WEST, EAST = "+12:00", "-10:00"
# The widest real crossing: just after midnight on the 11th to late on the 9th.
FAR_WEST, FAR_EAST = "+14:00", "-12:00"


def d(day: int) -> date:
    return date(2026, 3, day)


def days(*numbers: int) -> set[date]:
    return {d(number) for number in numbers}


def t(day: int, clock: str) -> str:
    """The UTC instant `clock` on that day of the synthetic month, as projection text."""
    return f"2026-03-{day:02d}T{clock}:00Z"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def shift(day: date, count: int) -> date:
    return date.fromordinal(
        max(date.min.toordinal(), min(date.max.toordinal(), day.toordinal() + count))
    )


def projection(record_type: str, identity: str, origin: str, modified: str, **record: Any) -> bytes:
    value = json.loads(VECTORS[f"{record_type}-maximal"])
    metadata = value["metadata"]
    metadata["id"] = f"{IDENTITY_MARKER}-{identity}"
    metadata["data_origin"]["package_name"] = origin
    metadata["client_record_id"] = HEALTH_MARKER
    metadata["last_modified_time"] = modified
    value["record"].update(record)
    value["record"] = {name: item for name, item in value["record"].items() if item is not None}
    return json.dumps(value, separators=(",", ":")).encode()


def contents(path: Path) -> dict[str, object]:
    """The whole database: version, every schema object, and every row of every table."""
    connection = sqlite3.connect(path)
    try:
        schema = connection.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"
        ).fetchall()
        tables = {
            name: sorted(connection.execute(f'SELECT * FROM "{name}"').fetchall(), key=repr)
            for (name,) in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            ).fetchall()
        }
        version = connection.execute("PRAGMA user_version").fetchone()[0]
    finally:
        connection.close()
    return {"version": version, "schema": schema, "tables": tables}


class Clock:
    """A test clock that counts its reads."""

    def __init__(self, value: datetime) -> None:
        self.value = value
        self.calls = 0

    def __call__(self) -> datetime:
        self.calls += 1
        return self.value


class Crash(BaseException):
    """A simulated process exit: not an Exception, so nothing may catch it."""


def raiser(error: BaseException) -> Callable[..., Any]:
    def hook(*args: Any, **kwargs: Any) -> Any:
        raise error

    return hook


class ViewProxy:
    """A read view that can cap evidence pages and run a hook after each read."""

    def __init__(self, view: Any, page: int | None, after_read: Callable[[], None] | None) -> None:
        self._view = view
        self._page = page
        self._after_read = after_read

    def __getattr__(self, name: str) -> Any:
        attribute = getattr(self._view, name)
        if not callable(attribute):
            return attribute

        def call(*args: Any, **kwargs: Any) -> Any:
            if name == "summary_evidence" and self._page is not None:
                bound = inspect.signature(attribute).bind(*args, **kwargs).arguments
                bound["limit"] = min(bound["limit"], self._page)
                result = attribute(**bound)
            else:
                result = attribute(*args, **kwargs)
            if self._after_read is not None:
                self._after_read()
            return result

        return call


class Delegating:
    """A real store that records its write calls and runs hooks around them."""

    def __init__(
        self,
        store: OperationalStore,
        *,
        before: dict[str, Callable[..., Any]] | None = None,
        after: dict[str, Callable[..., Any]] | None = None,
        page: int | None = None,
        after_read: Callable[[], None] | None = None,
    ) -> None:
        self._store = store
        self._before = before or {}
        self._after = after or {}
        self._page = page
        self._after_read = after_read
        self.calls: list[tuple[str, dict[str, Any]]] = []

    @contextmanager
    def read(self) -> Any:
        with self._store.read() as view:
            yield ViewProxy(view, self._page, self._after_read)

    def __getattr__(self, name: str) -> Any:
        attribute = getattr(self._store, name)
        if not callable(attribute):
            return attribute

        def call(*args: Any, **kwargs: Any) -> Any:
            bound = inspect.signature(attribute).bind(*args, **kwargs)
            bound.apply_defaults()
            self.calls.append((name, dict(bound.arguments)))
            if name in self._before:
                self._before[name]()
            result = attribute(*args, **kwargs)
            if name in self._after:
                self._after[name]()
            return result

        return call


class FakeWriter:
    """The worker's writer seam: operations run through .run, over one store."""

    def __init__(self, store: Any) -> None:
        self.store = store
        self.runs = 0

    def run(self, operation: Callable[[Any], Any]) -> Any:
        self.runs += 1
        return operation(self.store)


# ---- the independent whole-history oracle ----


def ends(outcome: Any) -> tuple[date, date]:
    revision = outcome.revision
    last = revision.end_local_date or revision.start_local_date
    return min(revision.start_local_date, last), max(revision.start_local_date, last)


def evidence_for(measure: str, items: Iterable[Any]) -> list[Any]:
    """The derive unit's evidence, copied from the store's evidence items."""
    module = MODULES[measure]

    def outcome(value: Any) -> Any:
        if value is None:
            return None
        facts = {
            "outcome_id": value.outcome_id,
            "kind": value.kind,
            "processor_version": value.processor_version,
            "policy_identity": value.policy_identity,
        }
        revision = value.revision
        if measure == STEPS:
            return module.StepsOutcome(**facts)
        if measure == HEART:
            first, last = (None, None) if revision is None else ends(value)
            body = None if revision is None else revision.body_bytes
            return module.Outcome(**facts, first_date=first, last_date=last, body_bytes=body)
        if measure == SLEEP:
            return module.SleepOutcome(
                **facts,
                header_bytes=None if revision is None else revision.header_bytes,
                body_bytes=None if revision is None else revision.body_bytes,
            )
        stored = (
            None
            if revision is None
            else module.RevisionBytes(revision.header_bytes, revision.body_bytes)
        )
        return module.WeightOutcome(**facts, revision=stored)

    def last(value: Any) -> Any:
        if measure != STEPS:
            return outcome(value)
        return module.StepsRevision(
            outcome_id=value.outcome_id,
            selection_id=value.selection_id,
            processor_version=value.processor_version,
            policy_identity=value.policy_identity,
            header_bytes=value.revision.header_bytes,
            body_bytes=value.revision.body_bytes,
        )

    names = {STEPS: "StepsEvidence", HEART: "RecordEvidence", SLEEP: "SleepEvidence"}
    build = getattr(module, names.get(measure, "WeightEvidence"))
    return [
        build(
            record_id=item.record_id,
            source_system_kind=item.source_system_kind,
            origin=item.origin,
            selection_id=item.selection_id,
            selection_kind=item.selection_kind,
            outcome=outcome(item.outcome),
            job_failed=item.job_failed,
            last_revision=last(item.last_revision),
        )
        for item in items
    ]


def policies_for(measure: str, records: Iterable[Any]) -> list[Any]:
    extra = {"measure": STEPS, "record_type": "steps"} if measure == STEPS else {}
    return [
        MODULES[measure].SelectionPolicy(
            policy_id=record.policy_id,
            origins=tuple((origin.source_system_kind, origin.origin) for origin in record.origins),
            first_date=record.first_date,
            last_date=record.last_date,
            **extra,
        )
        for record in records
    ]


class StoreCase(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "portal.sqlite3"
        self.free = PLENTY
        self.store = open_store(
            self.path,
            reserve_bytes=RESERVE,
            free_bytes=lambda _path: self.free,
            busy_timeout_ms=200,
        )
        self.addCleanup(self.store.close)
        self.ticks = 0
        self.sequence = 0
        self.edits = 0
        now = self.tick()
        offer = digest(b"synthetic-enrollment-code")
        self.store.record_enrollment_offer(offer, now + timedelta(days=1), now)
        self.store.enroll_installation(offer, INSTALLATION, digest(b"synthetic-fingerprint"), now)
        self.store.activate_installation(INSTALLATION, now)
        self.store.honor_generation(1, b'{"synthetic-advertisement":1}', now)
        self.generation = self.store.register_processor_generation(VERSIONS, now).generation_id

    # ---- building evidence through the published units ----

    def tick(self) -> datetime:
        """Building times advance by a second, so backoff and leases never come due by accident."""
        self.ticks += 1
        return T0 + timedelta(seconds=self.ticks)

    def modified(self) -> str:
        """A source modification time later than every earlier one, so a new version corrects."""
        self.edits += 1
        moment = datetime(2026, 4, 1, tzinfo=UTC) + timedelta(seconds=self.edits)
        return moment.strftime("%Y-%m-%dT%H:%M:%SZ")

    def archive(self, record_type: str, *items: BatchItem, change: bool = False) -> int:
        self.sequence += 1
        envelope = b'{"synthetic-envelope":%d}' % self.sequence
        self.store.archive_ingest_batch(
            MessageHeader(
                INSTALLATION,
                self.sequence,
                digest(envelope),
                1,
                self.tick(),
                envelope,
                b'{"synthetic-receipt":1}',
            ),
            IngestBatchRecord(
                record_type,
                1,
                "change-cycle" if change else "initial-snapshot",
                CHANGES if change else CYCLE,
                self.sequence,
                1,
                digest(b"synthetic-chain-%d" % self.sequence),
                items,
            ),
        )
        return self.sequence

    def deliver(self, record_type: str, *payloads: bytes) -> list[int]:
        """Archive one batch, index and reconcile every item: the Source Records, not processed."""
        sequence = self.archive(record_type, *(BatchItem(projection=data) for data in payloads))
        found = []
        for index, data in enumerate(payloads):
            envelope = decode_envelope(data, record_type, 1)
            assert not isinstance(envelope, Quarantine), envelope
            self.store.index_items(
                (
                    ProjectionEntry(
                        ItemPosition(INSTALLATION, sequence, index),
                        envelope.source_system_kind,
                        envelope.origin,
                        envelope.source_identity,
                        envelope.last_modified_time,
                    ),
                ),
                self.tick(),
            )
            with self.store.read() as view:
                record_id = view.source_record_id(
                    SourceKey(
                        envelope.source_system_kind,
                        envelope.origin,
                        record_type,
                        envelope.source_identity,
                    )
                )
            assert record_id is not None
            reconcile(self.store, record_id, self.tick())
            found.append(record_id)
        return found

    def selection(self, record_id: int) -> int:
        with self.store.read() as view:
            record = view.source_record(record_id)
        assert record is not None
        return record.selections[-1].selection_id

    def claimed(self, record_id: int, version: str) -> Any:
        now = self.tick()
        self.store.enqueue_processing(record_id, self.selection(record_id), version, 3, now)
        lease = self.store.claim_processing_job("synthetic-processor", LEASE, now)
        assert lease is not None and lease.record_id == record_id
        return lease

    def process(self, record_id: int, kind: str = "revision") -> int:
        """Process the record's current selection with the published processor."""
        with self.store.read() as view:
            record = view.source_record(record_id)
        assert record is not None
        lease = self.claimed(record_id, VERSIONS[record.key.record_type])
        result = execute_processing_job(self.store, lease, self.tick)
        self.assertEqual((result.disposition, result.outcome_kind), ("outcome-recorded", kind))
        return record_id

    def fail_processing(self, record_id: int, version: str) -> None:
        lease = self.claimed(record_id, version)
        self.store.fail_processing_job(
            lease.job_id, lease.fence, "deterministic", "synthetic-defect", None, self.tick()
        )

    def hand_write(
        self,
        record_id: int,
        first: date,
        last: date | None,
        version: str,
        header: bytes = b'{"synthetic-header":1}',
        body: bytes = b'{"synthetic-body":1}',
        policy_identity: str = "none",
    ) -> int:
        """Record a hand-written Canonical Revision for the record's current selection."""
        lease = self.claimed(record_id, version)
        revision = RevisionEntry(
            header,
            body,
            1,
            1,
            None if last is None else 2,
            first,
            last,
            "experienced",
            None if last is None else "experienced",
        )
        return self.store.complete_processing_job(
            lease.job_id,
            lease.fence,
            OutcomeEntry("revision", version, policy_identity, None, None, None, revision),
            self.tick(),
        ).outcome_id

    def hand_settle(self, record_id: int, version: str, kind: Any) -> None:
        """Record an outcome of the given kind, without a revision, for the current selection."""
        lease = self.claimed(record_id, version)
        self.store.complete_processing_job(
            lease.job_id,
            lease.fence,
            OutcomeEntry(kind, version, "none", "synthetic-reason", "/synthetic", None, None),
            self.tick(),
        )

    def add(
        self,
        measure: str,
        identity: str,
        start: str,
        end: str | None = None,
        *,
        origin: str = A,
        offsets: tuple[str | None, str | None] = (Z, Z),
        modified: str | None = None,
        process: bool = True,
        **record: Any,
    ) -> int:
        """Deliver one record of the measure's type, correcting any earlier one, and process it."""
        data = self.payload(
            measure,
            identity,
            start,
            end,
            origin=origin,
            offsets=offsets,
            modified=modified,
            **record,
        )
        (record_id,) = self.deliver(TYPES[measure], data)
        return self.process(record_id) if process else record_id

    def payload(
        self,
        measure: str,
        identity: str,
        start: str,
        end: str | None = None,
        *,
        origin: str = A,
        offsets: tuple[str | None, str | None] = (Z, Z),
        modified: str | None = None,
        **record: Any,
    ) -> bytes:
        if measure == WEIGHT:
            fields: dict[str, Any] = {
                "time": start,
                "zone_offset": offsets[0],
                "weight_grams": 70000,
            }
        else:
            fields = {
                "start_time": start,
                "end_time": end,
                "start_zone_offset": offsets[0],
                "end_zone_offset": offsets[1],
            }
            if measure == STEPS:
                fields["count"] = 100
            elif measure == HEART:
                fields["samples"] = [{"time": start, "beats_per_minute": 60}]
            else:
                fields["stages"] = []
        fields.update(record)
        return projection(TYPES[measure], identity, origin, modified or self.modified(), **fields)

    def retract(self, record_id: int) -> None:
        with self.store.read() as view:
            record = view.source_record(record_id)
        assert record is not None
        sequence = self.archive(
            record.key.record_type,
            BatchItem(retracted_identity=record.key.source_identity),
            change=True,
        )
        self.store.index_items(
            (RetractionEntry(ItemPosition(INSTALLATION, sequence, 0)),), self.tick()
        )
        reconcile(self.store, record_id, self.tick())

    def introduce(self, measure: str, *origins: str) -> None:
        """Make origins known to the store, which policies require, leaving no evidence or change."""
        for origin in origins:
            self.retract(self.add(measure, "known", t(28, "08:00"), t(28, "09:00"), origin=origin))
        self.acknowledge_all()

    def select_origins(
        self,
        measure: str,
        first: date | None,
        last: date | None,
        *origins: OriginKey,
        supersedes: tuple[int, ...] = (),
    ) -> int:
        return self.store.record_source_selection_policy(
            measure, TYPES[measure], origins or (OA,), first, last, supersedes, self.tick()
        ).policy_id

    def fallback(self, zone: str = "Asia/Kolkata", supersedes: tuple[int, ...] = ()) -> int:
        return self.store.record_fallback_timezone_policy(
            zone, None, supersedes, VERSIONS, 3, self.tick()
        ).policy.policy_id

    # ---- requesting ----

    def horizon(self) -> int:
        with self.store.read() as view:
            return max(
                (
                    policy.policy_id
                    for policy in (
                        *view.fallback_timezone_policies(),
                        *view.source_selection_policies(),
                    )
                ),
                default=0,
            )

    def target(self) -> SummaryTarget:
        return SummaryTarget(self.generation, self.horizon())

    def acknowledge_all(self) -> None:
        """Acknowledge every change and policy so far through the store, requesting nothing."""
        with self.store.read() as view:
            found = view.evidence_changes(100_000)
            waiting = view.policies_awaiting_refresh()
        ids: dict[str, list[int]] = {"outcome": [], "selection": [], "failed-job": []}
        for change in found.changes:
            ids[change.kind].append(change.change_id)
        self.store.request_summary_refresh(
            (),
            self.target(),
            1,
            self.tick(),
            acknowledge=EvidenceAcknowledgement(
                max(ids["outcome"], default=found.bookmark.outcomes_through),
                max(ids["selection"], default=found.bookmark.selections_through),
                tuple(ids["failed-job"]),
            ),
        )
        for policy_id in waiting:
            self.store.request_summary_refresh(
                (), self.target(), 1, self.tick(), policy_id=policy_id
            )

    def ask(self, store: Delegating | None = None, **options: Any) -> tuple[RequestResult, Any]:
        """Run one request pass: its result, and the arguments of its one write or None."""
        delegating = store or Delegating(self.store)
        result = request_refreshes(delegating, self.generation, Clock(self.tick()), **options)
        self.assertIsInstance(result, RequestResult)
        self.assertLessEqual(len(delegating.calls), 1)
        if not delegating.calls:
            return result, None
        name, call = delegating.calls[-1]
        self.assertEqual(name, "request_summary_refresh")
        self.assertEqual(result.keys, len(call["keys"]))
        self.assertEqual(len(set(call["keys"])), len(call["keys"]))
        return result, call

    def asked(self, call: Any) -> dict[str, set[date]]:
        """The requested dates of each measure, checking each key's record type."""
        found: dict[str, set[date]] = {}
        for key in call["keys"]:
            self.assertEqual(key.record_type, TYPES[key.measure])
            found.setdefault(key.measure, set()).add(key.local_date)
        return found

    def assertAsks(self, measure: str, expected: set[date], **options: Any) -> Any:
        """One pass over the waiting changes requests exactly these dates of one measure."""
        _, call = self.ask(**options)
        self.assertIsNotNone(call, "nothing was requested")
        self.assertEqual(self.asked(call), {measure: expected} if expected else {})
        return call

    # ---- executing ----

    def end_jobs(self) -> None:
        """Fail every open refresh job through the store, so the next claim is the test's own."""
        far = T0 + timedelta(days=3650)
        while (left := self.store.claim_summary_refresh(OTHER_OWNER, LEASE, far)) is not None:
            self.store.fail_summary_refresh(
                left.job_id, left.fence, "deterministic", "synthetic-end", None, far
            )

    def key(self, measure: str, day: date) -> SummaryKey:
        return SummaryKey(measure, TYPES[measure], day)

    def lease(
        self, key: SummaryKey, max_attempts: int = 5, target: SummaryTarget | None = None
    ) -> RefreshLease:
        """Request the key directly through the store and claim it, after ending any other job."""
        self.end_jobs()
        now = self.tick()
        self.store.request_summary_refresh((key,), target or self.target(), max_attempts, now)
        lease = self.store.claim_summary_refresh(OWNER, LEASE, now)
        assert lease is not None
        self.assertEqual(lease.key, key)
        return lease

    def execute(
        self, lease: RefreshLease, store: Any = None, clock: Clock | None = None, **options: Any
    ) -> RefreshResult:
        result = execute_summary_refresh(
            store or self.store, lease, clock or Clock(self.tick()), **options
        )
        self.assertIsInstance(result, RefreshResult)
        self.assertEqual((result.job_id, result.fence), (lease.job_id, lease.fence))
        self.assertIn(result.disposition, DISPOSITIONS)
        return result

    def refresh(self, measure: str, day: date, store: Any = None) -> RefreshResult:
        return self.execute(self.lease(self.key(measure, day)), store)

    def assertOutcome(
        self,
        result: RefreshResult,
        disposition: str,
        reason: str | None = None,
        retry_at: datetime | None = None,
    ) -> None:
        self.assertEqual(
            (result.disposition, result.reason, result.retry_at), (disposition, reason, retry_at)
        )

    def job(self, job_id: int) -> SummaryRefreshJob:
        with self.store.read() as view:
            found = view.summary_refresh_job(job_id)
        assert found is not None
        return found

    def stored(self, measure: str, day: date) -> tuple[StoredSummary, ...]:
        with self.store.read() as view:
            return view.summaries(self.key(measure, day))

    def derived(
        self, measure: str, day: date, target: SummaryTarget | None = None
    ) -> summary_contract.HealthSummary:
        """The published derive unit over the record type's whole history and every live policy."""
        module, record_type = MODULES[measure], TYPES[measure]
        with self.store.read() as view:
            whole = view.summary_evidence(
                measure, record_type, date.min, date.max, target or self.target(), 0, 1_000_000
            )
            positions = view.processed_positions(record_type, VERSIONS[record_type])
        window = module.evidence_window(
            local_date=day,
            evidence=evidence_for(
                measure,
                [
                    item
                    for item in whole.items
                    if ends(item.last_revision)[0] <= shift(day, 2)
                    and ends(item.last_revision)[1] >= shift(day, -2)
                ],
            ),
        )
        items = [
            item
            for item in whole.items
            if ends(item.last_revision)[0] <= window[1] and ends(item.last_revision)[1] >= window[0]
        ]
        policies = [
            policy
            for policy in whole.source_selection_policies
            if measure == SLEEP
            or (
                (policy.first_date or date.min) <= window[1]
                and (policy.last_date or date.max) >= window[0]
            )
        ]
        return getattr(module, FUNCTIONS[measure])(
            local_date=day,
            processor_version=VERSIONS[record_type],
            evidence=evidence_for(measure, items),
            policies=policies_for(measure, policies),
            positions=tuple(
                summary_contract.DeliveryPosition(
                    position.installation_id,
                    position.sequence,
                    position.receipt_time,
                    position.processed_at,
                )
                for position in positions
            ),
        )

    def assertStores(
        self,
        measure: str,
        day: date,
        state: str | None = None,
        store: Any = None,
        lease: RefreshLease | None = None,
    ) -> StoredSummary:
        """Refreshing the day, or executing its lease, stores exactly the whole-history derivation."""
        lease = lease or self.lease(self.key(measure, day))
        expected = self.derived(measure, day, lease.target)
        self.assertOutcome(self.execute(lease, store), "summary-stored")
        summary = self.stored(measure, day)[-1]
        self.assertEqual(
            (summary.header_bytes, summary.evidence_bytes, summary.body_bytes),
            (expected.header_bytes, expected.evidence_bytes, expected.body_bytes),
        )
        if state is not None:
            self.assertEqual(summary.primary_state, state)
        return summary

    def assertWritesNothing(self, operation: Callable[[], Any]) -> Any:
        before = contents(self.path)
        result = operation()
        self.assertEqual(contents(self.path), before, "the database changed")
        return result

    def assertRaisesUnchanged(
        self, expected: type[Exception], failure: str, operation: Callable[[], Any]
    ) -> Exception:
        before = contents(self.path)
        with self.assertRaises(expected) as caught:
            operation()
        self.assertEqual(caught.exception.args, (failure,))
        self.assertEqual(contents(self.path), before, f"{failure} changed the database")
        return caught.exception


def body(summary: StoredSummary) -> Any:
    assert summary.body_bytes is not None
    return json.loads(summary.body_bytes)


# ---------------------------------------------------------------- R1, R2


class R1R2Contract(unittest.TestCase):
    def test_contract_shape_and_dependencies(self) -> None:
        self.assertEqual(
            [CONTRACT[name] for name in ("contract_schema", "scope", "version", "kind")],
            [1, "refresh-summary-state", "1", "integration"],
        )
        self.assertEqual(
            [(item["scope"], item["version"]) for item in CONTRACT["dependencies"]],
            [
                ("operational-store", "6"),
                ("summary-contract", "1"),
                ("derive-daily-steps", "1"),
                ("derive-heart-rate-summary", "1"),
                ("derive-sleep-summary", "1"),
                ("derive-weight-series", "1"),
            ],
        )
        self.assertEqual(
            [(item["name"], item["outcome"]) for item in CONTRACT["named_failures"]],
            [
                ("processor-generation-unknown", "invariant-refusal"),
                ("summary-target-invalid", "invariant-refusal"),
                ("summary-request-invalid", "invariant-refusal"),
                ("summary-refresh-job-unknown", "invariant-refusal"),
                ("timestamp-invalid", "invariant-refusal"),
                ("store-busy", "retryable"),
                ("storage-reserve-exhausted", "retryable"),
            ],
        )
        oracle = CONTRACT["acceptance_oracle"]
        self.assertEqual(oracle["specification"], "packs/refresh-summary-state-1.spec.md")
        self.assertEqual(
            oracle["executable_tests"],
            {"python": "tests/acceptance/test_refresh_summary_state_1.py"},
        )
        self.assertEqual(oracle["runner"], "tests/acceptance/run_refresh_summary_state_1.sh")

    def test_effects_declaration_matches_contract(self) -> None:
        self.assertEqual(EFFECTS["effects_format"], 1)
        self.assertEqual(
            [(item["kind"], item["name"], item["outcome"]) for item in EFFECTS["effects"]],
            [
                ("action", "summary-refresh-request-write", "confirmed"),
                ("action", "summary-candidate-write", "confirmed"),
                ("action", "summary-refresh-failure-write", "confirmed"),
            ],
        )
        self.assertEqual(
            [item["name"] for item in EFFECTS["effects"]],
            [item["name"] for item in CONTRACT["observable_effects"]],
        )

    def test_scope_map_row_does_not_contradict_contract(self) -> None:
        row = next(
            line
            for line in SCOPE_MAP.splitlines()
            if line.startswith("| `refresh-summary-state` |")
        )
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        self.assertEqual(cells[1], "integration")
        self.assertEqual(
            set(re.findall(r"`([a-z0-9-]+)`", cells[-1])),
            {item["scope"] for item in CONTRACT["dependencies"]},
        )

    def test_each_measure_has_its_derive_unit(self) -> None:
        self.assertEqual(dict(DERIVATIONS), MODULES)
        self.assertEqual(set(DERIVATIONS), set(summary_contract.MEASURES))
        for measure, module in DERIVATIONS.items():
            self.assertEqual(module.MEASURE, measure)
            self.assertEqual((module.RECORD_TYPE,), summary_contract.MEASURES[measure])
        with self.assertRaises(TypeError):
            DERIVATIONS[STEPS] = derive_weight_series  # type: ignore[index]  # ty: ignore[invalid-assignment]
        self.assertEqual(REFRESH_ATTEMPTS, 50)


# ---------------------------------------------------------------- R3


class R3Target(StoreCase):
    def test_requests_use_the_newest_policy_horizon(self) -> None:
        self.introduce(WEIGHT, A, B)
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        _, call = self.ask()
        self.assertEqual(call["target"], SummaryTarget(self.generation, 0))
        self.assertEqual(call["max_attempts"], REFRESH_ATTEMPTS)
        # A policy of either kind counts, even when it was superseded or is of another measure.
        first = self.select_origins(WEIGHT, d(1), d(2))
        second = self.fallback()
        self.assertGreater(second, first)
        self.acknowledge_all()
        self.add(STEPS, "b", t(12, "08:00"), t(12, "09:00"))
        _, call = self.ask(max_attempts=7)
        self.assertEqual(call["target"], SummaryTarget(self.generation, second))
        self.assertEqual(call["max_attempts"], 7)
        third = self.select_origins(WEIGHT, d(1), d(2), OB, supersedes=(first,))
        _, call = self.ask()
        self.assertEqual(
            (call["policy_id"], call["target"]), (third, SummaryTarget(self.generation, third))
        )

    def test_unusable_generation_is_refused(self) -> None:
        partial = self.store.register_processor_generation(
            {"steps": VERSIONS["steps"]}, self.tick()
        ).generation_id
        for waiting in (False, True):
            for generation, failure in (
                (partial + 100, "processor-generation-unknown"),
                (partial, "summary-target-invalid"),
            ):
                with self.subTest(failure, waiting=waiting):
                    self.assertRaisesUnchanged(
                        StoreRefusal,
                        failure,
                        lambda generation=generation: request_refreshes(
                            self.store, generation, Clock(self.tick())
                        ),
                    )
            self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        # A generation that also maps other types is usable.
        wide = self.store.register_processor_generation(
            {**VERSIONS, "distance": PROCESSOR_VERSIONS["distance"]}, self.tick()
        ).generation_id
        result = request_refreshes(self.store, wide, Clock(self.tick()))
        self.assertEqual((result.source, result.keys), ("evidence", 1))


# ---------------------------------------------------------------- R4


class R4AffectedDays(StoreCase):
    def test_steps_change_refreshes_its_dates(self) -> None:
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        self.assertAsks(STEPS, days(10))
        self.add(STEPS, "b", t(10, "23:00"), t(12, "01:00"))
        self.assertAsks(STEPS, days(10, 11, 12))
        # Local dates count, not UTC dates.
        self.add(STEPS, "c", t(14, "22:00"), t(14, "23:00"), offsets=("+05:30", "+05:30"))
        self.assertAsks(STEPS, days(15))
        self.add(STEPS, "d", t(10, "12:30"), t(10, "20:30"), offsets=(WEST, EAST))
        self.assertAsks(STEPS, days(10, 11))
        self.add(STEPS, "e", t(10, "10:30"), t(10, "11:00"), offsets=(FAR_WEST, FAR_EAST))
        self.assertAsks(STEPS, days(9, 10, 11))

    def test_heart_rate_and_weight_refresh_two_dates_either_side(self) -> None:
        self.add(HEART, "a", t(10, "23:00"), t(11, "01:00"))
        self.assertAsks(HEART, days(8, 9, 10, 11, 12, 13))
        self.add(WEIGHT, "b", t(20, "08:00"))
        self.assertAsks(WEIGHT, days(18, 19, 20, 21, 22))
        self.add(HEART, "c", t(20, "12:30"), t(20, "20:30"), offsets=(WEST, EAST))
        self.assertAsks(HEART, days(18, 19, 20, 21, 22, 23))

    def test_sleep_change_refreshes_overlapping_wake_dates(self) -> None:
        self.add(SLEEP, "long", t(10, "20:00"), t(14, "08:00"), origin=B)
        self.add(SLEEP, "far", t(16, "22:00"), t(17, "06:00"), origin=B)
        self.add(SLEEP, "near", t(12, "22:00"), t(13, "06:00"), origin=B)
        self.add(SLEEP, "before", t(6, "01:00"), t(6, "06:00"), origin=B)
        self.acknowledge_all()
        self.add(SLEEP, "a", t(9, "22:00"), t(10, "21:00"))
        # Its own wake date, and the wake date of every session within two dates of its span.
        self.assertAsks(SLEEP, days(10, 13, 14))
        # Only the last date of the changed session counts, not each date it touches.
        self.add(SLEEP, "b", t(24, "22:00"), t(26, "06:00"))
        self.assertAsks(SLEEP, days(26))
        # A session that crosses the date line backwards is found as a neighbour.
        self.add(SLEEP, "line", t(2, "12:30"), t(2, "20:30"), offsets=(WEST, EAST))
        self.assertAsks(SLEEP, days(2))
        self.add(SLEEP, "c", t(4, "22:00"), t(5, "06:00"))
        self.assertAsks(SLEEP, days(2, 5, 6))

    def test_corrected_record_refreshes_old_and_new_dates(self) -> None:
        for measure, first, second in (
            (STEPS, days(10), days(20)),
            (HEART, days(8, 9, 10, 11, 12), days(18, 19, 20, 21, 22)),
            (SLEEP, days(10), days(20)),
            (WEIGHT, days(8, 9, 10, 11, 12), days(18, 19, 20, 21, 22)),
        ):
            with self.subTest(measure):
                self.add(measure, "a", t(10, "08:00"), t(10, "09:00"))
                self.assertAsks(measure, first)
                self.add(measure, "a", t(20, "08:00"), t(20, "09:00"))
                self.assertAsks(measure, first | second)

    def test_retraction_and_conflict_refresh_their_dates(self) -> None:
        for measure, expected in ((STEPS, days(10)), (WEIGHT, days(8, 9, 10, 11, 12))):
            with self.subTest(measure, change="retraction"):
                record = self.add(measure, "gone", t(10, "08:00"), t(10, "09:00"))
                self.acknowledge_all()
                self.retract(record)
                self.assertAsks(measure, expected)
            with self.subTest(measure, change="conflict"):
                same = self.modified()
                self.add(measure, "two", t(10, "08:00"), t(10, "09:00"), modified=same)
                self.acknowledge_all()
                self.add(
                    measure, "two", t(10, "08:00"), t(10, "09:30"), modified=same, process=False
                ) if measure == STEPS else self.add(
                    measure, "two", t(10, "08:00"), modified=same, process=False, weight_grams=71000
                )
                self.assertAsks(measure, expected)
        # A retracted session still refreshes the sessions it overlapped.
        self.add(SLEEP, "stays", t(10, "20:00"), t(12, "08:00"), origin=B)
        record = self.add(SLEEP, "gone", t(9, "22:00"), t(10, "22:00"))
        self.acknowledge_all()
        self.retract(record)
        self.assertAsks(SLEEP, days(10, 12))

    def test_failed_job_refreshes_its_dates(self) -> None:
        record = self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        self.add(STEPS, "a", t(20, "08:00"), t(20, "09:00"), process=False)
        self.acknowledge_all()
        self.fail_processing(record, VERSIONS["steps"])
        result, call = self.ask()
        self.assertEqual(self.asked(call), {STEPS: days(10)})
        self.assertEqual((result.source, result.changes), ("evidence", 1))
        self.assertEqual(len(call["acknowledge"].failed_jobs), 1)
        # A new outcome that is not a revision still refreshes the record's earlier dates.
        record = self.add(WEIGHT, "b", t(10, "08:00"))
        self.acknowledge_all()
        self.add(WEIGHT, "b", t(10, "08:00"), offsets=(None, None), process=False)
        self.process(record, "policy-pending")
        self.assertAsks(WEIGHT, days(8, 9, 10, 11, 12))

    def test_changes_that_affect_no_day(self) -> None:
        def nothing(changes: int) -> None:
            result, call = self.ask()
            self.assertEqual(result, RequestResult("evidence", changes, 0, False))
            self.assertEqual(call["keys"], ())
            self.assertWritesNothing(lambda: self.assertEqual(self.ask()[0].source, "none"))

        # A record type with no measure: its selection and its outcome.
        (record,) = self.deliver(
            "distance", projection("distance", "x", A, self.modified(), distance_meters=5)
        )
        lease = self.claimed(record, PROCESSOR_VERSIONS["distance"])
        execute_processing_job(self.store, lease, self.tick)
        nothing(2)
        # A first projection, and a correction, before processing.
        record = self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"), process=False)
        nothing(1)
        self.process(record)
        self.acknowledge_all()
        self.add(STEPS, "a", t(11, "08:00"), t(11, "09:00"), process=False)
        nothing(1)
        # An outcome and a failed job under another processor version.
        self.hand_write(record, d(15), d(15), "interpret-steps@2")
        nothing(1)
        self.fail_processing(record, "interpret-steps@3")
        nothing(1)
        # Those dates do not leak into the record's own later change.
        self.process(record)
        self.assertAsks(STEPS, days(10, 11))
        # A record that never had a revision.
        record = self.add(WEIGHT, "b", t(10, "08:00"), offsets=(None, None), process=False)
        self.process(record, "policy-pending")
        nothing(2)

    def test_dates_outside_the_calendar_are_dropped(self) -> None:
        first = self.add(WEIGHT, "first", t(10, "08:00"), process=False)
        self.hand_write(first, date.min, None, VERSIONS["weight"])
        self.assertAsks(WEIGHT, {date.min, date(1, 1, 2), date(1, 1, 3)})
        last = self.add(WEIGHT, "last", t(10, "08:00"), process=False)
        self.hand_write(last, date.max, None, VERSIONS["weight"])
        self.assertAsks(WEIGHT, {date.max, date(9999, 12, 30), date(9999, 12, 29)})


# ---------------------------------------------------------------- R5


class R5NothingIsLost(StoreCase):
    def test_request_and_acknowledgement_are_one_write(self) -> None:
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        self.add(STEPS, "b", t(10, "10:00"), t(11, "09:00"))
        self.add(WEIGHT, "c", t(10, "08:00"))
        with self.store.read() as view:
            found = view.evidence_changes(1000)
        clock = Clock(self.tick())
        delegating = Delegating(self.store)
        result = request_refreshes(delegating, self.generation, clock)
        self.assertEqual(result, RequestResult("evidence", len(found.changes), 7, False))
        ((name, call),) = delegating.calls
        self.assertEqual(
            (name, call["at"], clock.calls), ("request_summary_refresh", clock.value, 1)
        )
        self.assertIsNone(call["policy_id"])
        self.assertEqual(self.asked(call), {STEPS: days(10, 11), WEIGHT: days(8, 9, 10, 11, 12)})
        self.assertEqual(
            call["acknowledge"],
            EvidenceAcknowledgement(
                max(item.change_id for item in found.changes if item.kind == "outcome"),
                max(item.change_id for item in found.changes if item.kind == "selection"),
                (),
            ),
        )
        with self.store.read() as view:
            self.assertEqual(view.evidence_changes(1000).changes, ())
            (job,) = view.summary_refresh_jobs(self.key(STEPS, d(11)))
        self.assertEqual((job.state, job.max_attempts, job.not_before), ("queued", 50, clock.value))

    def test_crash_before_the_request_loses_no_change(self) -> None:
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        crashing = Delegating(self.store, before={"request_summary_refresh": raiser(Crash())})
        before = contents(self.path)
        with self.assertRaises(Crash):
            request_refreshes(crashing, self.generation, Clock(self.tick()))
        self.assertEqual(contents(self.path), before)
        after = Delegating(self.store, after={"request_summary_refresh": raiser(Crash())})
        with self.assertRaises(Crash):
            request_refreshes(after, self.generation, Clock(self.tick()))
        self.assertEqual(self.asked(after.calls[0][1]), {STEPS: days(10)})
        self.assertEqual(self.ask()[0], RequestResult("none", 0, 0, False))
        # A change that arrives between the read and the write is left for the next pass.
        self.add(STEPS, "b", t(12, "08:00"), t(12, "09:00"))
        racing = Delegating(
            self.store,
            before={
                "request_summary_refresh": lambda: self.add(
                    STEPS, "c", t(14, "08:00"), t(14, "09:00")
                )
            },
        )
        self.assertAsks(STEPS, days(12), store=racing)
        self.assertAsks(STEPS, days(14))

    def test_each_pass_reads_one_snapshot(self) -> None:
        # A change committed after any read of a pass is requested by that pass or the next one.
        reads = 0
        arrives = 0

        def after_read() -> None:
            nonlocal reads
            reads += 1
            if reads == arrives:
                self.add(STEPS, f"late-{arrives}", t(20, "08:00"), t(21, "09:00"))

        while True:
            reads, arrives = 0, arrives + 1
            self.add(STEPS, f"early-{arrives}", t(10, "08:00"), t(11, "09:00"))
            _, call = self.ask(Delegating(self.store, after_read=after_read))
            if reads < arrives:
                break
            with self.subTest(after_read=arrives):
                asked = self.asked(call)[STEPS]
                self.assertIn(asked, (days(10, 11), days(10, 11, 20, 21)))
                following = self.ask()[1]
                if 20 not in {day.day for day in asked}:
                    self.assertEqual(self.asked(following), {STEPS: days(20, 21)})
                else:
                    self.assertIsNone(following)
        self.assertGreater(arrives, 1, "the pass read nothing")

    def test_paging_reaches_every_change(self) -> None:
        records = {}
        for day in range(1, 8):
            records[day] = self.add(STEPS, str(day), t(day, "08:00"), t(day, "09:00"))
        self.retract(records[3])
        self.add(STEPS, "4", t(24, "08:00"), t(24, "09:00"), process=False)
        self.fail_processing(records[4], VERSIONS["steps"])
        with self.store.read() as view:
            total = len(view.evidence_changes(1000).changes)
        for limit in (1, 2, 3, total, total + 1):
            with self.subTest(limit=limit):
                copy = self.path.with_name(f"copy-{limit}.sqlite3")
                source, target = sqlite3.connect(self.path), sqlite3.connect(copy)
                source.backup(target)
                source.close()
                target.close()
                store = open_store(copy, reserve_bytes=0)
                self.addCleanup(store.close)
                seen: set[date] = set()
                changes = 0
                for _ in range(total + 1):
                    delegating = Delegating(store)
                    result, call = self.ask(delegating, limit=limit)
                    if call is None:
                        break
                    self.assertLessEqual(result.changes, limit)
                    self.assertEqual(result.more, result.changes == limit)
                    changes += result.changes
                    seen |= self.asked(call).get(STEPS, set())
                self.assertEqual(result, RequestResult("none", 0, 0, False))
                self.assertEqual((changes, seen), (total, days(1, 2, 3, 4, 5, 6, 7)))

    def test_idle_pass_writes_nothing(self) -> None:
        clock = Clock(NAIVE)
        result = self.assertWritesNothing(
            lambda: request_refreshes(self.store, self.generation, clock)
        )
        self.assertEqual((result, clock.calls), (RequestResult("none", 0, 0, False), 0))
        # An idle pass also succeeds when the store could not write.
        self.free = 0
        self.assertEqual(self.ask()[0].source, "none")

    def test_invalid_configuration_is_refused(self) -> None:
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        for options in ({"limit": 0}, {"max_attempts": 0}, {"max_attempts": 101}):
            with self.subTest(options):
                self.assertRaisesUnchanged(
                    StoreRefusal,
                    "summary-request-invalid",
                    lambda options=options: request_refreshes(
                        self.store, self.generation, Clock(self.tick()), **options
                    ),
                )


# ---------------------------------------------------------------- R6


class R6Policies(StoreCase):
    def assertPolicy(self, policy_id: int, measure: str, expected: set[date], **options: Any):
        with self.store.read() as view:
            before = view.evidence_changes(1000)
        result, call = self.ask(**options)
        self.assertEqual((result.source, result.changes, result.more), ("policy", 0, True))
        self.assertEqual((call["policy_id"], call["acknowledge"]), (policy_id, None))
        self.assertEqual(self.asked(call), {measure: expected} if expected else {})
        with self.store.read() as view:
            self.assertNotIn(policy_id, view.policies_awaiting_refresh())
            self.assertEqual(view.evidence_changes(1000), before)

    def test_selection_policy_refreshes_the_days_it_covers(self) -> None:
        self.introduce(HEART, A)
        for day in (5, 9, 10, 12, 13, 20):
            self.add(STEPS, f"s{day}", t(day, "08:00"), t(day, "09:00"))
            self.add(WEIGHT, f"w{day}", t(day, "08:00"))
        self.add(STEPS, "span", t(12, "23:00"), t(14, "01:00"))
        self.acknowledge_all()
        policy = self.select_origins(STEPS, d(10), d(12))
        # Every date of every record that touches the range, and no other measure.
        self.assertPolicy(policy, STEPS, days(10, 12, 13, 14))
        policy = self.select_origins(WEIGHT, d(12), d(12))
        self.assertPolicy(policy, WEIGHT, days(10, 11, 12, 13, 14))
        self.add(SLEEP, "a", t(9, "22:00"), t(10, "21:00"))
        self.add(SLEEP, "b", t(10, "20:00"), t(12, "08:00"), origin=B)
        self.acknowledge_all()
        policy = self.select_origins(SLEEP, d(12), d(12))
        self.assertPolicy(policy, SLEEP, days(10, 12))
        # Open-ended ranges reach the ends of the calendar.
        self.assertPolicy(self.select_origins(HEART, None, None), HEART, set())
        policy = self.select_origins(STEPS, None, d(9))
        self.assertPolicy(policy, STEPS, days(5, 9))
        policy = self.select_origins(STEPS, d(20), None)
        self.assertPolicy(policy, STEPS, days(20))

    def test_superseding_policy_refreshes_the_old_range(self) -> None:
        self.introduce(STEPS, B)
        for day in (5, 10, 20):
            self.add(STEPS, str(day), t(day, "08:00"), t(day, "09:00"))
        old = self.select_origins(STEPS, d(5), d(10))
        self.acknowledge_all()
        new = self.select_origins(STEPS, d(20), d(20), OB, supersedes=(old,))
        self.assertPolicy(new, STEPS, days(5, 10, 20))

    def test_policy_replaced_before_a_pass_is_not_forgotten(self) -> None:
        self.introduce(STEPS, B)
        for day in (2, 5, 10, 20, 25):
            self.add(STEPS, str(day), t(day, "08:00"), t(day, "09:00"))
        first = self.select_origins(STEPS, d(2), d(5))
        other = self.select_origins(STEPS, d(25), d(25))
        self.acknowledge_all()
        second = self.select_origins(STEPS, d(10), d(10), OB, supersedes=(first, other))
        third = self.select_origins(STEPS, d(20), d(20), OB, supersedes=(second,))
        with self.store.read() as view:
            self.assertEqual(view.policies_awaiting_refresh(), (third,))
        self.assertPolicy(third, STEPS, days(2, 5, 10, 20, 25))

    def test_selection_policy_finds_date_line_records(self) -> None:
        self.add(STEPS, "line", t(10, "12:30"), t(10, "20:30"), offsets=(WEST, EAST))
        self.acknowledge_all()
        policy = self.select_origins(STEPS, d(10), d(10))
        self.assertPolicy(policy, STEPS, days(10, 11))
        policy = self.select_origins(STEPS, d(11), d(11))
        self.assertPolicy(policy, STEPS, days(10, 11))

    def test_policy_reads_every_page(self) -> None:
        for day in range(1, 8):
            self.add(STEPS, str(day), t(day, "08:00"), t(day, "09:00"))
        self.acknowledge_all()
        policy = self.select_origins(STEPS, d(1), d(6))
        self.assertPolicy(
            policy, STEPS, days(1, 2, 3, 4, 5, 6), store=Delegating(self.store, page=2)
        )

    def test_fallback_policy_is_linked_without_keys(self) -> None:
        record = self.add(WEIGHT, "a", t(10, "20:00"), offsets=(None, None), process=False)
        self.process(record, "policy-pending")
        self.acknowledge_all()
        policy = self.fallback()
        self.assertPolicy(policy, WEIGHT, set())
        self.assertEqual(self.ask()[0], RequestResult("none", 0, 0, False))
        # The reprocessing it queued gives a new outcome, which requests the day. The published
        # processing unit does not read recorded policies yet, so the outcome is hand-written.
        lease = self.store.claim_processing_job("synthetic-processor", LEASE, self.tick())
        assert lease is not None and lease.record_id == record
        revision = RevisionEntry(b"{}", b"{}", 1, 1, None, d(11), None, "inferred", None)
        self.store.complete_processing_job(
            lease.job_id,
            lease.fence,
            OutcomeEntry(
                "revision",
                VERSIONS["weight"],
                f"synthetic-policy-{policy}",
                None,
                None,
                None,
                revision,
            ),
            self.tick(),
        )
        self.assertAsks(WEIGHT, days(9, 10, 11, 12, 13))

    def test_each_policy_is_requested_once(self) -> None:
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        first = self.select_origins(STEPS, d(10), d(10))
        second = self.fallback()
        third = self.select_origins(STEPS, d(11), d(12))
        # Policies come first, lowest identity first, one to a pass; then the waiting changes.
        self.assertPolicy(first, STEPS, days(10))
        self.assertPolicy(second, STEPS, set())
        self.assertPolicy(third, STEPS, set())
        result, call = self.ask()
        self.assertEqual((result.source, call["policy_id"]), ("evidence", None))
        self.assertEqual(self.ask()[0].source, "none")
        # Every pass used the newest horizon, so one job serves both requests for the day.
        with self.store.read() as view:
            (job,) = view.summary_refresh_jobs(self.key(STEPS, d(10)))
        self.assertEqual(job.target, SummaryTarget(self.generation, third))


# ---------------------------------------------------------------- R7


class R7Evidence(StoreCase):
    def test_each_measure_derives_from_real_evidence(self) -> None:
        self.add(STEPS, "s1", t(10, "08:00"), t(10, "09:00"), count=1200)
        self.add(STEPS, "s2", t(10, "10:00"), t(10, "11:00"), count=34)
        self.add(STEPS, "s3", t(11, "10:00"), t(11, "11:00"), count=5)
        summary = self.assertStores(STEPS, d(10), "measured")
        self.assertEqual(body(summary), {"steps": 1234})
        samples = [
            {"time": t(10, "08:10"), "beats_per_minute": 61},
            {"time": t(10, "08:20"), "beats_per_minute": 81},
        ]
        self.add(HEART, "h", t(10, "08:00"), t(10, "09:00"), samples=samples)
        summary = self.assertStores(HEART, d(10), "measured")
        self.assertTrue({"61", "81"} <= set(re.findall(r"\d+", str(body(summary)))))
        self.add(SLEEP, "z", t(9, "22:00"), t(10, "06:00"))
        summary = self.assertStores(SLEEP, d(10), "measured")
        self.assertEqual(body(summary)["totals"]["session_count"], 1)
        self.add(WEIGHT, "w", t(10, "08:00"), weight_grams=70500.5)
        summary = self.assertStores(WEIGHT, d(10), "measured")
        self.assertIn(b"70500.5", summary.body_bytes or b"")
        # A day with no evidence is stored as missing.
        for measure in TYPES:
            with self.subTest(measure):
                summary = self.assertStores(measure, d(28), "missing")
                self.assertEqual((summary.body_bytes, summary.contributors), (None, ()))

    def test_every_kind_of_evidence_reaches_the_derivation(self) -> None:
        def correct(measure: str, **changes: Any) -> int:
            """A processed record, then a second version of it that is not processed."""
            self.add(measure, "a", t(10, "08:00"), t(10, "09:00"), modified=changes.get("modified"))
            changes = {"end": t(10, "09:30"), **changes}
            if measure == WEIGHT:
                changes["weight_grams"] = 71000
            return self.add(measure, "a", t(10, "08:00"), process=False, **changes)

        for measure in TYPES:
            with self.subTest(measure, evidence="failed job"):
                self.fail_processing(correct(measure), VERSIONS[TYPES[measure]])
                self.assertStores(measure, d(10), "failed")
            with self.subTest(measure, evidence="source conflict"):
                correct(measure, modified=self.modified())
                self.assertStores(measure, d(10), "unresolved")
            with self.subTest(measure, evidence="policy-pending outcome"):
                self.process(correct(measure, offsets=(None, None)), "policy-pending")
                self.assertStores(measure, d(10), "policy-pending")
            for kind, state in (("quarantine", "quarantined"), ("unmodeled", "unresolved")):
                with self.subTest(measure, evidence=f"{kind} outcome"):
                    self.hand_settle(correct(measure), VERSIONS[TYPES[measure]], kind)
                    self.assertStores(measure, d(10), state)

    def test_policy_identity_of_an_outcome_reaches_the_derivation(self) -> None:
        for measure in TYPES:
            with self.subTest(measure):
                version = VERSIONS[TYPES[measure]]
                record = self.add(measure, "a", t(10, "08:00"), t(10, "09:00"))
                with self.store.read() as view:
                    real = view.processing_outcomes(record)[-1].revision
                assert real is not None
                before = self.selection(record)
                # A second version, as a processor that used a timezone policy would record it.
                self.add(measure, "a", t(10, "08:00"), t(10, "09:00"), process=False)
                named = b'"policy_identity":"synthetic-policy"'
                header = real.header_bytes
                for old, new in (
                    (b'"policy_identity":"none"', named),
                    (
                        b'"selection_id":"%d"' % before,
                        b'"selection_id":"%d"' % self.selection(record),
                    ),
                ):
                    self.assertEqual(header.count(old), 1)
                    header = header.replace(old, new)
                self.hand_write(
                    record,
                    real.start_local_date,
                    real.end_local_date,
                    version,
                    header,
                    real.body_bytes,
                    "synthetic-policy",
                )
                summary = self.assertStores(measure, d(10), "measured")
                self.assertIn(named, summary.evidence_bytes)

    def test_evidence_is_read_in_pages(self) -> None:
        for measure in TYPES:
            for origin in (A, B):
                for hour in ("08", "12", "16"):
                    self.add(
                        measure,
                        f"{origin}{hour}",
                        t(10, f"{hour}:00"),
                        t(10, f"{hour}:30"),
                        origin=origin,
                    )
            for day in (9, 11):
                self.add(measure, str(day), t(day, "08:00"), t(day, "09:00"))
            self.select_origins(measure, d(9), d(11), OB)
        for page in (1, 2):
            for measure in TYPES:
                with self.subTest(measure, page=page):
                    store = Delegating(self.store, page=page)
                    summary = self.assertStores(measure, d(10), "measured", store)
                    self.assertEqual(len(summary.contributors), 3)

    def test_policies_are_passed_once_across_pages(self) -> None:
        for measure in TYPES:
            self.introduce(measure, B)
            for number in range(3):
                self.add(
                    measure,
                    str(number),
                    t(10, f"{8 + number:02d}:00"),
                    t(10, f"{8 + number:02d}:30"),
                )
            first = self.select_origins(measure, d(9), d(9))
            second = self.select_origins(measure, d(10), d(10))
            self.select_origins(measure, d(11), d(12), OB)
            with self.subTest(measure):
                passed: list[int] = []
                real = getattr(MODULES[measure], FUNCTIONS[measure])

                def spy(*args: Any, real=real, passed=passed, **kwargs: Any) -> Any:
                    kwargs["policies"] = tuple(kwargs["policies"])
                    passed.extend(policy.policy_id for policy in kwargs["policies"])
                    return real(*args, **kwargs)

                with patch.object(MODULES[measure], FUNCTIONS[measure], spy):
                    store = Delegating(self.store, page=1)
                    self.assertOutcome(self.refresh(measure, d(10), store), "summary-stored")
                self.assertEqual(len(passed), len(set(passed)))
                self.assertIn(second, passed)
                if measure == STEPS:
                    self.assertNotIn(first, passed)
                (summary,) = self.stored(measure, d(10))
                self.assertEqual(summary.source_selection_policy, second)

    def test_long_sleep_session_widens_the_window(self) -> None:
        self.add(SLEEP, "long", t(5, "20:00"), t(10, "08:00"))
        # It overlaps the first hours of the long session, five dates before the wake date.
        other = self.add(SLEEP, "early", t(5, "14:00"), t(5, "21:00"), origin=B)
        summary = self.assertStores(SLEEP, d(10), "unresolved")
        self.assertIn("unallocatable-interval", summary.evidence_conditions)
        self.retract(other)
        self.assertStores(SLEEP, d(10), "measured")

        # An overlapping session's local dates can lie two dates before the long session starts.
        self.add(SLEEP, "east", t(15, "10:30"), t(20, "08:00"), offsets=(FAR_WEST, Z))
        self.add(
            SLEEP, "west", t(15, "08:00"), t(15, "11:00"), origin=B, offsets=(FAR_EAST, FAR_EAST)
        )
        self.assertStores(SLEEP, d(20), "unresolved")

    def test_overlapping_session_uses_its_own_policy(self) -> None:
        self.add(SLEEP, "night", t(6, "00:00"), t(6, "08:00"))
        self.add(SLEEP, "days", t(6, "04:00"), t(9, "08:00"), origin=B)
        self.assertStores(SLEEP, d(6), "unresolved")
        # The overlapping session wakes three dates later, under a policy that excludes it.
        policy = self.select_origins(SLEEP, d(9), d(9), OA)
        self.assertStores(SLEEP, d(6), "measured")
        # A policy that replaces it admits the session again, and only the new one applies.
        self.introduce(SLEEP, B)
        self.select_origins(SLEEP, d(9), d(9), OA, OB, supersedes=(policy,))
        self.assertStores(SLEEP, d(6), "unresolved")

    def test_policies_are_those_live_at_the_target_horizon(self) -> None:
        for measure in TYPES:
            self.introduce(measure, B)
            self.add(measure, "a", t(10, "08:00"), t(10, "09:00"))
            self.add(measure, "b", t(10, "12:00"), t(10, "13:00"), origin=B)
            # A policy recorded after the claim does not apply to the claimed job.
            lease = self.lease(self.key(measure, d(10)))
            first = self.select_origins(measure, d(10), d(10), OA)
            with self.subTest(measure, horizon="before any policy"):
                summary = self.assertStores(measure, d(10), lease=lease)
                self.assertIsNone(summary.source_selection_policy)
            # Nor does a later policy hide the one it supersedes.
            lease = self.lease(self.key(measure, d(10)))
            second = self.select_origins(measure, d(10), d(10), OB, supersedes=(first,))
            with self.subTest(measure, horizon="before the policy was superseded"):
                summary = self.assertStores(measure, d(10), lease=lease)
                self.assertEqual(summary.source_selection_policy, first)
            with self.subTest(measure, horizon="after the policy was superseded"):
                summary = self.assertStores(measure, d(10))
                self.assertEqual(summary.source_selection_policy, second)

    def test_pending_date_line_record_is_seen_at_the_window_edge(self) -> None:
        self.add(HEART, "day", t(10, "08:00"), t(10, "09:00"))
        record = self.add(HEART, "line", t(12, "12:30"), t(12, "20:30"), offsets=(WEST, EAST))
        self.assertStores(HEART, d(10), "measured")
        self.add(HEART, "line", t(12, "12:30"), t(12, "20:00"), offsets=(WEST, EAST), process=False)
        result = self.refresh(HEART, d(10))
        self.assertEqual(
            (result.disposition, result.reason),
            ("retry-scheduled", "heart-rate-summary-evidence-pending"),
        )
        self.process(record)

    def test_window_read_equals_whole_history(self) -> None:
        for measure in TYPES:
            chance = random.Random(f"refresh-summary-state@1 {measure}")
            for number in range(14):
                day = chance.randint(8, 14)
                hour = chance.randint(0, 23)
                start = datetime(2026, 3, day, hour, tzinfo=UTC)
                length = chance.choice((1, 5, 9, 30) if measure == SLEEP else (1, 2, 5))
                end = start + timedelta(hours=length)
                offsets = chance.choice(((Z, Z), ("+05:30", "+05:30"), ("-08:00", "-07:00")))
                record = self.add(
                    measure,
                    str(number),
                    start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    origin=chance.choice((A, A, B)),
                    offsets=offsets,
                )
                if chance.random() < 0.15:
                    self.retract(record)
            self.select_origins(measure, d(9), d(10), OA)
            self.select_origins(measure, d(11), d(12), OA, OB)
            for day in range(6, 18):
                with self.subTest(measure, day=day):
                    self.assertStores(measure, d(day), store=Delegating(self.store, page=5))

    def test_first_and_last_calendar_dates_are_stored(self) -> None:
        for measure in TYPES:
            self.add(measure, "a", t(10, "08:00"), t(10, "09:00"))
            for day in (date.min, date.max):
                with self.subTest(measure, day=day):
                    self.assertStores(measure, day, "missing")

    def test_evidence_comes_from_one_snapshot(self) -> None:
        reads = 0
        arrives = 0

        def after_read() -> None:
            nonlocal reads
            reads += 1
            if reads == arrives:
                self.add(STEPS, f"late-{arrives}", t(10, "12:00"), t(10, "13:00"))

        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        self.select_origins(STEPS, d(10), d(10))
        while True:
            reads, arrives = 0, arrives + 1
            before = self.derived(STEPS, d(10))
            result = self.refresh(STEPS, d(10), Delegating(self.store, after_read=after_read))
            self.assertOutcome(result, "summary-stored")
            if reads < arrives:
                break
            with self.subTest(after_read=arrives):
                after = self.derived(STEPS, d(10))
                self.assertNotEqual(before.header_bytes, after.header_bytes)
                self.assertIn(
                    self.stored(STEPS, d(10))[-1].header_bytes,
                    (before.header_bytes, after.header_bytes),
                )
        self.assertGreater(arrives, 2, "the execution read nothing")


# ---------------------------------------------------------------- R8


class R8StoredSummary(StoreCase):
    def test_stored_fields_match_the_decoded_bytes(self) -> None:
        for measure in TYPES:
            self.add(measure, "a", t(10, "08:00"), t(10, "09:00"))
            # An equal-time second origin gives an unresolved day with a condition.
            self.add(measure, "b", t(11, "08:00"), t(11, "09:00"))
            self.add(measure, "c", t(11, "08:00"), t(11, "09:00"), origin=B)
            policy = self.select_origins(measure, d(10), d(10))
            for day, applied in ((d(10), policy), (d(11), None), (d(20), None)):
                with self.subTest(measure, day=day):
                    summary = self.assertStores(measure, day)
                    decoded = summary_contract.decode_summary(
                        summary.header_bytes, summary.evidence_bytes, summary.body_bytes
                    )
                    header = decoded.header
                    self.assertEqual(
                        (header.measure, header.record_type, header.local_date),
                        (measure, TYPES[measure], day),
                    )
                    self.assertEqual(
                        (
                            summary.contract_version,
                            summary.derivation_version,
                            summary.processor_version,
                            summary.source_selection_policy,
                            summary.primary_state,
                            summary.evidence_conditions,
                        ),
                        (
                            header.contract_version,
                            header.derivation_version,
                            header.processor_version,
                            header.source_selection_policy,
                            header.primary_state,
                            header.evidence_conditions,
                        ),
                    )
                    self.assertEqual(summary.source_selection_policy, applied)
                    self.assertEqual(bool(summary.evidence_conditions), day == d(11))
                    self.assertEqual(
                        [dataclasses.astuple(item) for item in summary.watermark],
                        [dataclasses.astuple(item) for item in header.watermark.positions],
                    )
                    self.assertEqual(summary.summary_sha256, decoded.summary_sha256)
                    self.assertEqual(summary.target, self.target())

    def test_contributors_are_the_contributing_outcomes(self) -> None:
        records = [
            self.add(
                STEPS, str(number), t(10, f"{8 + number:02d}:00"), t(10, f"{8 + number:02d}:30")
            )
            for number in range(3)
        ]
        # The first record is corrected last, so outcome order is not record order.
        self.add(STEPS, "0", t(10, "08:00"), t(10, "08:20"))
        self.add(STEPS, "other", t(10, "20:00"), t(11, "02:00"))
        with self.store.read() as view:
            expected = sorted(view.processing_outcomes(record)[-1].outcome_id for record in records)
        summary = self.assertStores(STEPS, d(10), "partial")
        self.assertEqual(summary.contributors, tuple(expected))

    def test_newer_evidence_supersedes_the_result(self) -> None:
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        self.ask()
        lease = self.store.claim_summary_refresh(OWNER, LEASE, self.tick())
        assert lease is not None

        def newer() -> None:
            self.add(STEPS, "b", t(10, "10:00"), t(10, "11:00"))
            self.ask()

        result = self.execute(
            lease, Delegating(self.store, before={"complete_summary_refresh": newer})
        )
        self.assertOutcome(result, "superseded")
        self.assertEqual(self.stored(STEPS, d(10)), ())
        self.assertEqual(self.job(lease.job_id).state, "queued")
        again = self.store.claim_summary_refresh(OWNER, LEASE, self.tick())
        assert again is not None
        self.assertEqual(again.job_id, lease.job_id)
        self.assertOutcome(self.execute(again), "summary-stored")
        self.assertEqual(body(self.stored(STEPS, d(10))[0]), {"steps": 200})

    def test_identical_result_is_not_stored_twice(self) -> None:
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        first = self.assertStores(STEPS, d(10))
        self.assertOutcome(self.refresh(STEPS, d(10)), "summary-stored")
        self.assertEqual(self.stored(STEPS, d(10)), (first,))
        # Another day's record moves only the watermark, which is part of the summary.
        self.add(STEPS, "b", t(20, "08:00"), t(20, "09:00"))
        second = self.assertStores(STEPS, d(10))
        self.assertEqual(self.stored(STEPS, d(10)), (first, second))
        self.assertEqual(first.body_bytes, second.body_bytes)
        self.assertNotEqual(first.watermark, second.watermark)


# ---------------------------------------------------------------- R9


class R9StillProcessing(StoreCase):
    def test_pending_record_is_retried(self) -> None:
        for measure in TYPES:
            with self.subTest(measure):
                record = self.add(measure, "a", t(10, "08:00"), t(10, "09:00"))
                self.add(measure, "a", t(10, "08:00"), t(10, "09:30"), process=False)
                lease = self.lease(self.key(measure, d(10)))
                clock = Clock(self.tick())
                reason = f"{measure}-evidence-pending"
                self.assertOutcome(
                    self.execute(lease, clock=clock),
                    "retry-scheduled",
                    reason,
                    clock.value + timedelta(seconds=60),
                )
                job = self.job(lease.job_id)
                self.assertEqual((job.state, job.history[-1].reason), ("queued", reason))
                self.assertEqual(self.stored(measure, d(10)), ())
                self.process(record)
                again = self.store.claim_summary_refresh(OWNER, LEASE, job.not_before)
                assert again is not None
                self.assertOutcome(self.execute(again), "summary-stored")

    def test_missing_position_is_retried(self) -> None:
        for measure in TYPES:
            with self.subTest(measure):
                done, waiting = self.deliver(
                    TYPES[measure],
                    self.payload(measure, "a", t(10, "08:00"), t(10, "09:00")),
                    self.payload(measure, "b", t(20, "08:00"), t(20, "09:00")),
                )
                self.process(done)
                lease = self.lease(self.key(measure, d(10)))
                clock = Clock(self.tick())
                self.assertOutcome(
                    self.execute(lease, clock=clock),
                    "retry-scheduled",
                    "summary-position-pending",
                    clock.value + timedelta(seconds=60),
                )
                self.process(waiting)
                again = self.store.claim_summary_refresh(
                    OWNER, LEASE, clock.value + timedelta(seconds=60)
                )
                assert again is not None
                self.assertOutcome(self.execute(again), "summary-stored")

    def test_exhausted_day_restarts_when_its_record_settles(self) -> None:
        record = self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:30"), process=False, count=7)
        self.acknowledge_all()
        lease = self.lease(self.key(STEPS, d(10)), max_attempts=2)
        first = self.execute(lease)
        self.assertEqual(first.disposition, "retry-scheduled")
        assert first.retry_at is not None
        again = self.store.claim_summary_refresh(OWNER, LEASE, first.retry_at)
        assert again is not None
        result = self.execute(again, clock=Clock(first.retry_at))
        self.assertOutcome(result, "job-failed", "retries-exhausted")
        self.assertEqual(self.job(lease.job_id).history[-1].reason, "daily-steps-evidence-pending")
        self.process(record)
        self.assertAsks(STEPS, days(10))
        new = self.store.claim_summary_refresh(OWNER, LEASE, self.tick())
        assert new is not None
        self.assertNotEqual(new.job_id, lease.job_id)
        self.assertOutcome(self.execute(new), "summary-stored")
        self.assertEqual(body(self.stored(STEPS, d(10))[0]), {"steps": 7})

    def test_backoff_doubles_and_is_capped(self) -> None:
        policy = RetryPolicy()
        self.assertEqual((policy.base_seconds, policy.max_seconds), (60, 900))
        expected = [60, 120, 240, 480, 900, 900]
        self.assertEqual(
            [policy.delay(attempt) for attempt in range(1, 7)],
            [timedelta(seconds=seconds) for seconds in expected],
        )
        self.assertEqual(policy.delay(REFRESH_ATTEMPTS), timedelta(seconds=900))
        self.assertEqual(RetryPolicy(5, 12).delay(3), timedelta(seconds=12))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            policy.base_seconds = 1  # type: ignore[misc]  # ty: ignore[invalid-assignment]
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:30"), process=False)
        cases: tuple[tuple[dict[str, Any], list[int]], ...] = (
            ({}, expected),
            ({"retry": RetryPolicy(5, 12)}, [5, 10, 12, 12]),
        )
        for options, delays in cases:
            lease = self.lease(self.key(STEPS, d(10)), len(delays) + 1)
            for seconds in delays:
                with self.subTest(options, seconds=seconds):
                    clock = Clock(lease.expires_at - timedelta(seconds=LEASE - 1))
                    result = self.execute(lease, clock=clock, **options)
                    self.assertEqual(result.retry_at, clock.value + timedelta(seconds=seconds))
                    claimed = self.store.claim_summary_refresh(OWNER, LEASE, result.retry_at)
                    assert claimed is not None
                    lease = claimed
            self.assertOutcome(self.execute(lease, **options), "job-failed", "retries-exhausted")


# ---------------------------------------------------------------- R10


class R10Faults(StoreCase):
    def assertFails(self, measure: str, reason: str, store: Any = None) -> None:
        lease = self.lease(self.key(measure, d(10)))
        self.assertOutcome(self.execute(lease, store), "job-failed", reason)
        job = self.job(lease.job_id)
        self.assertEqual((job.state, job.failure, job.attempts), ("failed", reason, 1))
        self.assertEqual(self.stored(measure, d(10)), ())

    def test_derive_failures_fail_the_job(self) -> None:
        for measure, module in MODULES.items():
            record = self.add(measure, "a", t(10, "08:00"), t(10, "09:00"))
            for failure in module.FAILURES:
                error = FAILURE_CLASSES[measure](failure)
                with (
                    self.subTest(failure),
                    patch.object(module, FUNCTIONS[measure], raiser(error)),
                ):
                    if failure.endswith("-evidence-pending"):
                        result = self.refresh(measure, d(10))
                        self.assertEqual(
                            (result.disposition, result.reason), ("retry-scheduled", failure)
                        )
                    else:
                        self.assertFails(measure, failure)
            # Bytes that no processor wrote are refused by the derive unit itself.
            self.add(measure, "a", t(10, "08:00"), t(10, "09:30"), process=False)
            last = None if measure == WEIGHT else d(10)
            self.hand_write(record, d(10), last, VERSIONS[TYPES[measure]])
            with self.subTest(measure, bytes="broken"):
                self.assertFails(measure, module.FAILURES[0])
                with patch.object(module, "evidence_window", raiser(error)):
                    self.assertFails(measure, error.failure)

    def test_unsupported_processor_version_fails_the_job(self) -> None:
        record = self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        self.generation = self.store.register_processor_generation(
            {**VERSIONS, "steps": "interpret-steps@2"}, self.tick()
        ).generation_id
        self.fail_processing(record, "interpret-steps@2")
        self.assertFails(STEPS, "daily-steps-processor-unsupported")

    def test_unknown_measure_fails_the_job(self) -> None:
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        for measure, record_type in ((STEPS, "weight"), ("synthetic-measure", "steps")):
            with self.subTest(measure, record_type=record_type):
                lease = self.lease(SummaryKey(measure, record_type, d(10)))
                self.assertOutcome(self.execute(lease), "job-failed", "summary-measure-unknown")

    def test_store_refusals_fail_the_job(self) -> None:
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        for failure in ("summary-entry-invalid", "summary-contributor-invalid"):
            with self.subTest(failure):
                store = Delegating(
                    self.store, before={"complete_summary_refresh": raiser(StoreRefusal(failure))}
                )
                self.assertFails(STEPS, failure, store)

    def assertRetried(self, reason: str, store: Any = None) -> None:
        lease = self.lease(self.key(STEPS, d(10)))
        clock = Clock(self.tick())
        self.assertOutcome(
            self.execute(lease, store, clock),
            "retry-scheduled",
            reason,
            clock.value + timedelta(seconds=60),
        )
        job = self.job(lease.job_id)
        self.assertEqual((job.state, job.history[-1].reason), ("queued", reason))

    def test_moved_watermark_is_retried(self) -> None:
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        error = StoreRefusal("summary-watermark-invalid")
        self.assertRetried(
            "summary-watermark-invalid",
            Delegating(self.store, before={"complete_summary_refresh": raiser(error)}),
        )

    def test_unexpected_error_is_retried(self) -> None:
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        for name in ("derive_daily_steps", "evidence_window"):
            for error in (RuntimeError(HEALTH_MARKER), MemoryError(), AssertionError()):
                with (
                    self.subTest(name, error=type(error).__name__),
                    patch.object(derive_daily_steps, name, raiser(error)),
                ):
                    self.assertRetried("refresh-unexpected-failure")

    def test_interrupt_writes_nothing(self) -> None:
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        lease = self.lease(self.key(STEPS, d(10)))
        for error in (KeyboardInterrupt, SystemExit, Crash):
            with (
                self.subTest(error.__name__),
                patch.object(derive_daily_steps, "derive_daily_steps", raiser(error())),
            ):
                before = contents(self.path)
                with self.assertRaises(error):
                    self.execute(lease)
                self.assertEqual(contents(self.path), before)
        self.assertOutcome(self.execute(lease), "summary-stored")

    def test_failure_with_newer_evidence_runs_again(self) -> None:
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        for failure, delay in (
            ("daily-steps-invariant-violated", 0),
            ("daily-steps-evidence-pending", 60),
        ):
            with self.subTest(failure):
                lease = self.lease(self.key(STEPS, d(10)), max_attempts=1)
                key, target = lease.key, lease.target
                self.store.request_summary_refresh((key,), target, 1, self.tick())
                clock = Clock(self.tick())
                error = derive_daily_steps.DailyStepsFailure(failure)
                with patch.object(derive_daily_steps, "derive_daily_steps", raiser(error)):
                    result = self.execute(lease, clock=clock)
                retry_at = clock.value + timedelta(seconds=delay)
                self.assertOutcome(result, "retry-scheduled", failure, retry_at)
                again = self.store.claim_summary_refresh(OWNER, LEASE, retry_at)
                assert again is not None
                self.assertEqual(again.job_id, lease.job_id)
                self.assertOutcome(self.execute(again), "summary-stored")


# ---------------------------------------------------------------- R11


class R11Leases(StoreCase):
    def setUp(self) -> None:
        super().setUp()
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))

    def day(self) -> RefreshLease:
        return self.lease(self.key(STEPS, d(10)))

    def reclaim(self, lease: RefreshLease) -> RefreshLease:
        later = self.store.claim_summary_refresh(
            OTHER_OWNER, LEASE, lease.expires_at + timedelta(seconds=1)
        )
        assert later is not None
        self.assertEqual((later.job_id, later.fence), (lease.job_id, lease.fence + 1))
        return later

    def assertNothing(self, lease: RefreshLease, disposition: str) -> None:
        """Executing the lease writes nothing, reads no time, and calls no derivation."""
        clock = Clock(NAIVE)
        with patch.object(derive_daily_steps, "derive_daily_steps", raiser(AssertionError())):
            result = self.assertWritesNothing(lambda: self.execute(lease, clock=clock))
        self.assertOutcome(result, disposition)
        self.assertEqual(clock.calls, 0)

    def test_reclaimed_lease_is_lost(self) -> None:
        lease = self.day()
        later = self.reclaim(lease)
        self.assertNothing(lease, "lease-lost")
        self.assertOutcome(self.execute(later), "summary-stored")
        self.assertNothing(lease, "lease-lost")
        # The lease is taken between the read and the write, for either kind of write.
        for name, failure in (
            ("complete_summary_refresh", None),
            ("fail_summary_refresh", RuntimeError()),
        ):
            with self.subTest(name):
                lease = self.day()
                taken: list[RefreshLease] = []
                store = Delegating(
                    self.store,
                    before={
                        name: lambda lease=lease, taken=taken: taken.append(self.reclaim(lease))
                    },
                )
                real = derive_daily_steps.derive_daily_steps
                stand_in = real if failure is None else raiser(failure)
                with patch.object(derive_daily_steps, "derive_daily_steps", stand_in):
                    self.assertOutcome(self.execute(lease, store), "lease-lost")
                self.assertEqual(self.job(lease.job_id).history[-1].result, None)
                self.assertOutcome(self.execute(taken[0]), "summary-stored")

    def test_repeat_is_already_recorded(self) -> None:
        lease = self.day()
        self.execute(lease)
        self.assertNothing(lease, "already-recorded")
        # Superseded, retried, and failed attempts are recorded results too.
        lease = self.day()
        self.store.request_summary_refresh((lease.key,), lease.target, 5, self.tick())
        self.assertOutcome(self.execute(lease), "superseded")
        self.assertNothing(lease, "already-recorded")
        again = self.store.claim_summary_refresh(OWNER, LEASE, self.tick())
        assert again is not None
        self.assertNothing(lease, "already-recorded")
        with patch.object(derive_daily_steps, "derive_daily_steps", raiser(RuntimeError())):
            self.assertEqual(self.execute(again).disposition, "retry-scheduled")
        self.assertNothing(again, "already-recorded")
        later = self.store.claim_summary_refresh(OWNER, LEASE, self.job(again.job_id).not_before)
        assert later is not None
        error = derive_daily_steps.DailyStepsFailure("daily-steps-invariant-violated")
        with patch.object(derive_daily_steps, "derive_daily_steps", raiser(error)):
            self.assertEqual(self.execute(later).disposition, "job-failed")
        self.assertNothing(later, "already-recorded")
        # The same lease's result is committed by a concurrent run just before the write.
        lease = self.day()
        store = Delegating(
            self.store, before={"complete_summary_refresh": lambda: self.execute(lease)}
        )
        self.assertOutcome(self.execute(lease, store), "already-recorded")

    def test_unknown_job_is_refused(self) -> None:
        lease = self.day()
        self.assertRaisesUnchanged(
            StoreRefusal,
            "summary-refresh-job-unknown",
            lambda: self.execute(replace(lease, job_id=lease.job_id + 1000)),
        )

    def test_expired_but_held_lease_completes(self) -> None:
        lease = self.day()
        clock = Clock(lease.expires_at + timedelta(days=1))
        self.assertOutcome(self.execute(lease, clock=clock), "summary-stored")
        self.assertEqual(self.stored(STEPS, d(10))[0].recorded_at, clock.value)

    def test_crash_before_write_recovers_by_reclaim(self) -> None:
        expected = self.derived(STEPS, d(10))
        lease = self.day()
        before = contents(self.path)
        with self.assertRaises(Crash):
            self.execute(
                lease,
                Delegating(self.store, before={"complete_summary_refresh": raiser(Crash())}),
            )
        self.assertEqual(contents(self.path), before)
        later = self.reclaim(lease)
        with self.assertRaises(Crash):
            self.execute(
                later, Delegating(self.store, after={"complete_summary_refresh": raiser(Crash())})
            )
        (summary,) = self.stored(STEPS, d(10))
        self.assertEqual(summary.header_bytes, expected.header_bytes)
        self.assertNothing(later, "already-recorded")

    def test_one_write_per_execution(self) -> None:
        def names(store: Delegating) -> list[str]:
            self.assertLessEqual({name for name, _ in store.calls}, WRITES)
            return [name for name, _ in store.calls]

        store = Delegating(self.store)
        clock = Clock(self.tick())
        lease = self.day()
        self.execute(lease, store, clock)
        self.assertEqual(names(store), ["complete_summary_refresh"])
        self.assertEqual(
            {name: store.calls[0][1][name] for name in ("job_id", "fence", "at")},
            {"job_id": lease.job_id, "fence": lease.fence, "at": clock.value},
        )
        store = Delegating(self.store)
        with patch.object(derive_daily_steps, "derive_daily_steps", raiser(RuntimeError())):
            self.execute(self.day(), store)
        self.assertEqual(names(store), ["fail_summary_refresh"])

    def test_store_retryables_pass_through(self) -> None:
        for name, stand_in in (
            ("complete_summary_refresh", derive_daily_steps.derive_daily_steps),
            ("fail_summary_refresh", raiser(RuntimeError(HEALTH_MARKER))),
        ):
            lease = self.day()
            for failure in ("store-busy", "storage-reserve-exhausted"):
                error = StoreRetryable(failure)
                store = Delegating(self.store, before={name: raiser(error)})
                with (
                    self.subTest(name, failure=failure),
                    patch.object(derive_daily_steps, "derive_daily_steps", stand_in),
                ):
                    raised = self.assertRaisesUnchanged(
                        StoreRetryable,
                        failure,
                        lambda store=store, lease=lease: self.execute(lease, store),
                    )
                    self.assertIs(raised, error)
            self.free = 0
            self.assertRaisesUnchanged(
                StoreRetryable, "storage-reserve-exhausted", lambda lease=lease: self.execute(lease)
            )
            self.free = PLENTY
            self.assertOutcome(self.execute(lease), "summary-stored")
        self.free = 0
        self.assertRaisesUnchanged(StoreRetryable, "storage-reserve-exhausted", self.ask)
        self.free = PLENTY
        self.assertAsks(STEPS, days(10))
        # A real second writer holds the database.
        lease = self.day()
        blocker = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(blocker.close)
        blocker.execute("BEGIN IMMEDIATE")
        with self.assertRaises(StoreRetryable) as caught:
            self.execute(lease)
        self.assertEqual(caught.exception.failure, "store-busy")
        blocker.execute("ROLLBACK")
        self.assertOutcome(self.execute(lease), "summary-stored")


# ---------------------------------------------------------------- R12


class R12DateLine(StoreCase):
    def crossing(self, measure: str) -> int:
        record = self.add(measure, "line", t(10, "12:30"), t(10, "20:30"), offsets=(WEST, EAST))
        with self.store.read() as view:
            revision = view.processing_outcomes(record)[-1].revision
        assert revision is not None
        self.assertEqual((revision.start_local_date, revision.end_local_date), (d(11), d(10)))
        return record

    def test_widest_crossing_is_found_on_every_date(self) -> None:
        self.add(STEPS, "wide", t(10, "10:30"), t(10, "11:00"), offsets=(FAR_WEST, FAR_EAST))
        for day in (9, 10, 11):
            with self.subTest(day=day):
                self.assertStores(STEPS, d(day), "unresolved")
        self.acknowledge_all()
        for day in (9, 10, 11):
            with self.subTest(policy=day):
                self.select_origins(STEPS, d(day), d(day))
                self.assertAsks(STEPS, days(9, 10, 11))

    def test_reversed_steps_interval_is_unresolved(self) -> None:
        self.crossing(STEPS)
        for day in (10, 11):
            summary = self.assertStores(STEPS, d(day), "unresolved")
            self.assertEqual(summary.contributors, ())
        self.assertStores(STEPS, d(9), "missing")
        self.assertStores(STEPS, d(12), "missing")

    def test_reversed_heart_rate_record_is_unresolved(self) -> None:
        self.crossing(HEART)
        self.add(HEART, "day", t(9, "08:00"), t(9, "09:00"))
        states = {9: "measured", 10: "unresolved", 11: "unresolved"}
        for day in range(8, 14):
            with self.subTest(day=day):
                self.assertStores(HEART, d(day), states.get(day, "missing"))

    def test_reversed_sleep_session_fails_only_its_own_day(self) -> None:
        self.crossing(SLEEP)
        for day in (9, 11, 12):
            self.add(SLEEP, str(day), t(day, "00:30"), t(day, "06:00"))
        self.assertOutcome(self.refresh(SLEEP, d(10)), "job-failed", "summary-contributor-invalid")
        self.assertEqual(self.stored(SLEEP, d(10)), ())
        for day in (9, 11, 12):
            with self.subTest(day=day):
                self.assertStores(SLEEP, d(day), "measured")


# ---------------------------------------------------------------- R13


class R13TimePrivacyScale(StoreCase):
    def test_time_comes_only_from_the_clock(self) -> None:
        self.add(STEPS, "a", t(10, "08:00"), t(10, "09:00"))
        lease = self.lease(self.key(STEPS, d(10)))
        self.assertRaisesUnchanged(
            StoreRefusal, "timestamp-invalid", lambda: self.execute(lease, clock=Clock(NAIVE))
        )
        with patch.object(derive_daily_steps, "derive_daily_steps", raiser(RuntimeError())):
            self.assertRaisesUnchanged(
                StoreRefusal, "timestamp-invalid", lambda: self.execute(lease, clock=Clock(NAIVE))
            )
        self.assertRaisesUnchanged(
            StoreRefusal,
            "timestamp-invalid",
            lambda: request_refreshes(self.store, self.generation, Clock(NAIVE)),
        )
        # Any timezone names its instant, and one reading serves the whole call.
        clock = Clock(self.tick().astimezone(IST))
        self.assertOutcome(self.execute(lease, clock=clock), "summary-stored")
        self.assertEqual(
            (
                clock.calls,
                self.stored(STEPS, d(10))[0].recorded_at,
                self.job(lease.job_id).closed_at,
            ),
            (1, clock.value, clock.value),
        )
        clock = Clock(self.tick().astimezone(IST))
        request_refreshes(self.store, self.generation, clock)
        with self.store.read() as view:
            job = view.summary_refresh_jobs(self.key(STEPS, d(10)))[-1]
        self.assertEqual((clock.calls, job.enqueued_at), (1, clock.value))
        # A refused completion and its failure share the reading.
        self.acknowledge_all()
        lease = self.store.claim_summary_refresh(OWNER, LEASE, self.tick())
        assert lease is not None
        clock = Clock(self.tick())
        refused = StoreRefusal("summary-entry-invalid")
        store = Delegating(self.store, before={"complete_summary_refresh": raiser(refused)})
        self.execute(lease, store, clock)
        self.assertEqual((clock.calls, self.job(lease.job_id).closed_at), (1, clock.value))

    def test_results_and_reasons_are_health_data_free(self) -> None:
        markers = (HEALTH_MARKER, IDENTITY_MARKER, ORIGIN_MARKER, "2026-03", "2026, 3")
        self.assertEqual(
            [field.name for field in dataclasses.fields(RequestResult)],
            ["source", "changes", "keys", "more"],
        )
        self.assertEqual(
            [field.name for field in dataclasses.fields(RefreshResult)],
            ["job_id", "fence", "disposition", "reason", "retry_at"],
        )
        texts: list[str] = []
        with self.assertNoLogs(level=logging.DEBUG):
            self.add(SLEEP, "a", t(9, "22:00"), t(10, "06:00"), notes=HEALTH_MARKER)
            texts.append(repr(self.ask()[0]))
            lease = self.store.claim_summary_refresh(OWNER, LEASE, self.tick())
            assert lease is not None
            stored = self.execute(lease)
            texts.append(repr(stored))
            texts.append(repr(self.execute(lease)))
            for error in (
                RuntimeError(HEALTH_MARKER),
                derive_sleep_summary.SleepSummaryFailure("sleep-summary-input-invalid"),
            ):
                with patch.object(derive_sleep_summary, "derive_sleep_summary", raiser(error)):
                    lease = self.lease(self.key(SLEEP, d(10)))
                    texts.append(repr(self.execute(lease)))
                    lease = self.lease(self.key(SLEEP, d(11)))
                    try:
                        self.execute(lease, clock=Clock(NAIVE))
                    except StoreRefusal as refusal:
                        texts.append(repr(refusal) + str(refusal))
                    texts.append(repr(self.execute(lease)))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            stored.reason = HEALTH_MARKER  # type: ignore[misc]  # ty: ignore[invalid-assignment]
        connection = sqlite3.connect(self.path)
        try:
            texts.extend(
                str(row[0])
                for table, column in (
                    ("summary_refresh_attempts", "reason"),
                    ("summary_refresh_jobs", "failure"),
                )
                for row in connection.execute(f'SELECT "{column}" FROM "{table}"')
            )
        finally:
            connection.close()
        self.assertGreater(len(texts), 10)
        for text in texts:
            for marker in markers:
                self.assertNotIn(marker, text)

    def test_dense_heart_rate_day_refreshes(self) -> None:
        for day in range(8, 13):
            for origin in (A, B):
                samples = [
                    {
                        "time": t(day, f"{minute // 60:02d}:{minute % 60:02d}"),
                        "beats_per_minute": 60 + minute % 40,
                    }
                    for minute in range(1439)
                ]
                self.add(
                    HEART,
                    f"{day}{origin}",
                    t(day, "00:00"),
                    t(day, "23:59"),
                    origin=origin,
                    samples=samples,
                )
        self.select_origins(HEART, d(8), d(12))
        lease = self.lease(self.key(HEART, d(10)))
        started = time.perf_counter()
        result = self.execute(lease)
        elapsed = time.perf_counter() - started
        self.assertOutcome(result, "summary-stored")
        self.assertEqual(self.stored(HEART, d(10))[0].primary_state, "measured")
        self.assertLess(elapsed, 30, "one dense day must refresh well inside the limit")


# ---------------------------------------------------------------- R14


class R14WholePath(unittest.TestCase):
    """The worker's own stages and writer, then request passes and leased executions."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "portal.db"
        self.writer = ingress.PortalWriter(self.path, reserve_bytes=0, role="worker")
        self.addCleanup(self.writer.close)
        self.now = T0
        self.sequence = 0
        self.edits = 0

        def prepare(store: Any) -> int:
            offer = digest(b"synthetic-offer")
            store.record_enrollment_offer(offer, T0 + timedelta(hours=1), T0)
            store.enroll_installation(offer, INSTALLATION, digest(b"synthetic-fingerprint"), T0)
            store.activate_installation(INSTALLATION, T0)
            store.honor_generation(1, b'{"synthetic-advertisement":1}', T0)
            return store.register_processor_generation(VERSIONS, T0).generation_id

        self.generation = self.writer.run(prepare)
        self.requester = make_refresh_requester(self.writer, self.generation, clock=self.clock)
        self.handler = make_refresh_handler(self.writer, clock=self.clock)

    def clock(self) -> datetime:
        self.now += timedelta(milliseconds=1)
        return self.now

    def archive(self, record_type: str, *items: BatchItem, change: bool = False) -> None:
        self.sequence += 1
        sequence = self.sequence
        envelope = b"synthetic-envelope-%d" % sequence
        header = MessageHeader(
            INSTALLATION, sequence, digest(envelope), 1, self.clock(), envelope, b"receipt"
        )
        batch = IngestBatchRecord(
            record_type,
            1,
            "change-cycle" if change else "initial-snapshot",
            CHANGES if change else CYCLE,
            sequence,
            1,
            "0" * 64,
            items,
        )
        self.writer.run(lambda store: store.archive_ingest_batch(header, batch))

    def record(self, record_type: str, identity: str, origin: str = A, **fields: Any) -> BatchItem:
        self.edits += 1
        modified = f"2026-04-01T00:00:{self.edits:02d}Z"
        return BatchItem(projection=projection(record_type, identity, origin, modified, **fields))

    def interval(self, day: int, hour: int, **fields: Any) -> dict[str, Any]:
        return {
            "start_time": t(day, f"{hour:02d}:00"),
            "end_time": t(day, f"{hour:02d}:30"),
            "start_zone_offset": Z,
            "end_zone_offset": Z,
            **fields,
        }

    def work(self) -> set[tuple[str, int]]:
        """Run the worker's stages, every request pass, and every refresh: the days refreshed."""
        settings = worker_module.WorkerSettings(self.path, 0, processor_versions=PROCESSOR_VERSIONS)
        elapsed = [0.0]
        worker_module.Worker(
            self.writer,
            settings,
            handler=make_job_handler(self.writer, clock=self.clock),
            clock=self.clock,
            monotonic=lambda: elapsed[0],
            sleep=lambda seconds: elapsed.__setitem__(0, elapsed[0] + seconds),
        ).run(max_cycles=6)
        for _ in range(20):
            if self.requester().source == "none":
                break
        else:
            self.fail("the requester never became idle")
        refreshed = set()
        for _ in range(200):
            lease = self.writer.run(
                lambda store: store.claim_summary_refresh(OWNER, LEASE, self.clock())
            )
            if lease is None:
                return refreshed
            result = self.handler(lease)
            self.assertEqual((result.disposition, result.reason), ("summary-stored", None))
            refreshed.add((lease.key.measure, lease.key.local_date.day))
        self.fail("refreshing never finished")

    def newest(self, measure: str, day: int) -> StoredSummary:
        """The candidate a reader takes: the highest policy horizon, then the newest."""
        with self.writer.store.read() as view:
            found = view.summaries(SummaryKey(measure, TYPES[measure], d(day)))
        return max(found, key=lambda item: (item.target.policy_horizon, item.summary_id))

    def test_archived_batches_become_daily_summaries(self) -> None:
        self.archive(
            "steps",
            self.record("steps", "s1", **self.interval(10, 8, count=100)),
            self.record("steps", "s2", **self.interval(10, 9, count=23)),
            self.record("steps", "s3", **self.interval(12, 9, count=7)),
        )
        samples = [{"time": t(10, "08:10"), "beats_per_minute": 64}]
        self.archive(
            "heart-rate", self.record("heart-rate", "h", **self.interval(10, 8, samples=samples))
        )
        self.archive(
            "sleep-session", self.record("sleep-session", "z", **self.interval(10, 2, stages=[]))
        )
        self.archive(
            "weight",
            self.record("weight", "w", time=t(10, "08:00"), zone_offset=Z, weight_grams=70000),
        )
        refreshed = self.work()
        self.assertEqual(
            refreshed,
            {(STEPS, 10), (STEPS, 12), (SLEEP, 10)}
            | {(measure, day) for measure in (HEART, WEIGHT) for day in range(8, 13)},
        )
        self.assertEqual(body(self.newest(STEPS, 10)), {"steps": 123})
        for measure in TYPES:
            self.assertEqual(self.newest(measure, 10).primary_state, "measured")
        for measure in (HEART, WEIGHT):
            self.assertEqual(self.newest(measure, 8).primary_state, "missing")
        self.assertEqual(self.work(), set())

    def test_later_changes_update_their_days(self) -> None:
        self.archive(
            "steps",
            *(
                self.record("steps", f"{day}{origin}", origin, **self.interval(day, 8, count=day))
                for day in (10, 12, 14)
                for origin in (A, B)
            ),
        )
        self.work()
        for day in (10, 12, 14):
            self.assertEqual(self.newest(STEPS, day).primary_state, "unresolved")
        # A new policy chooses one origin for two of the days.
        policy = self.writer.run(
            lambda store: store.record_source_selection_policy(
                STEPS, "steps", (OA,), d(10), d(12), (), self.clock()
            )
        ).policy_id
        self.assertEqual(self.work(), {(STEPS, 10), (STEPS, 12)})
        self.assertEqual(body(self.newest(STEPS, 10)), {"steps": 10})
        self.assertEqual(self.newest(STEPS, 12).source_selection_policy, policy)
        self.assertEqual(self.newest(STEPS, 14).primary_state, "unresolved")
        # A correction moves a record to another day.
        self.archive(
            "steps",
            self.record("steps", f"10{A}", A, **self.interval(12, 10, count=500)),
            change=True,
        )
        self.assertEqual(self.work(), {(STEPS, 10), (STEPS, 12)})
        self.assertEqual(self.newest(STEPS, 10).primary_state, "missing")
        self.assertEqual(body(self.newest(STEPS, 12)), {"steps": 512})
        # A deletion leaves the other origin's record alone on its day.
        self.archive("steps", BatchItem(retracted_identity=f"{IDENTITY_MARKER}-14{B}"), change=True)
        self.assertEqual(self.work(), {(STEPS, 14)})
        self.assertEqual(body(self.newest(STEPS, 14)), {"steps": 14})

    def test_worker_callables_run_through_the_writer(self) -> None:
        self.archive("steps", self.record("steps", "a", **self.interval(10, 8, count=3)))
        self.work()
        with self.writer.store.read() as view:
            newest = view.summaries(SummaryKey(STEPS, "steps", d(10)))[-1]
        store = open_store(self.path, reserve_bytes=0)
        self.addCleanup(store.close)
        writer = FakeWriter(store)
        before = contents(self.path)
        requester = make_refresh_requester(writer, self.generation)
        handler = make_refresh_handler(writer)
        self.assertEqual((writer.runs, contents(self.path)), (0, before))
        self.assertEqual((requester().source, writer.runs), ("none", 1))
        # The default clock is the timezone-aware wall clock.
        now = datetime.now(UTC)
        store.request_summary_refresh((newest.key,), newest.target, 1, now)
        lease = store.claim_summary_refresh(OWNER, LEASE, now)
        assert lease is not None
        self.assertEqual((handler(lease).disposition, writer.runs), ("summary-stored", 2))
        with store.read() as view:
            job = view.summary_refresh_job(lease.job_id)
        assert job is not None and job.closed_at is not None
        self.assertTrue(now <= job.closed_at <= datetime.now(UTC))


if __name__ == "__main__":
    unittest.main()
