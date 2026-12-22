"""Supervise published store operations; job and summary semantics belong to the handlers.

Discovery has a minimum interval even under sustained job load. Every discovery
stage, the claim queue, and the summary refresh queue gets a bounded turn, so no
stage drains its backlog before another runs. Refresh turns wait for a processing
backlog, up to an interval. Future export queues must join these bounded turns.
"""

from __future__ import annotations  # noqa: I001  # Preserve the published module import order and import-time behavior.

import argparse
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import logging
import math
from pathlib import Path
import signal
import threading
import time
from types import MappingProxyType
from uuid import uuid4

from activity_tracker_portal import (
    execute_processing_job,
    operational_store as store_module,
    refresh_summary_state,
)
from activity_tracker_portal.ingress import PortalWriter, PortalWriterBusy
from activity_tracker_portal.interpret_source_projection import Quarantine, decode_envelope
from activity_tracker_portal.operational_store import (
    Lease,
    ProjectionEntry,
    RefreshLease,
    RetractionEntry,
    StoreRefusal,
    StoreRetryable,
)
from activity_tracker_portal.reconcile_source_record import (
    ReconcileRefusal,
    ReconcileRetryable,
    reconcile,
)

LOG = logging.getLogger("activity_tracker_portal.worker")

# The most request passes in one refresh turn. A pass reads up to 500 evidence changes
# or one policy; what is left waits for the next turn.
MAX_REQUEST_PASSES = 20


@dataclass(frozen=True)
class WorkerSettings:
    """Worker JSON config: required store path/reserve, optional scheduling knobs."""

    store_path: Path
    reserve_bytes: int
    processor_versions: Mapping[str, str] = field(
        default_factory=lambda: dict(execute_processing_job.PROCESSOR_VERSIONS)
    )
    batch_size: int = 100
    claim_batch_size: int = 10
    max_discovery_window: int = 10000
    refusal_retry_seconds: float = 60.0
    discovery_interval: float = 30.0
    idle_seconds: float = 1.0
    max_idle_seconds: float = 30.0
    lease_seconds: int = 60
    max_attempts: int = 3
    refresh_batch_size: int = 10
    refresh_interval: float = 300.0
    # A refresh lease is never renewed, so it must outlast refresh-summary-state@1's
    # 30-second limit for one dense day (its R13 and Decision 12).
    refresh_lease_seconds: int = 300

    def __post_init__(self) -> None:
        try:
            if not str(self.store_path) or "\x00" in str(self.store_path):
                raise ValueError
            if type(self.reserve_bytes) is not int or self.reserve_bytes < 0:
                raise ValueError
            for value, minimum, maximum in (
                (self.batch_size, 1, 1000),
                (self.claim_batch_size, 1, 1000),
                (self.lease_seconds, 1, 86400),
                (self.max_attempts, 1, 100),
                (self.max_discovery_window, 1, 10000),
                (self.refresh_batch_size, 1, 1000),
                (self.refresh_lease_seconds, 31, 86400),
            ):
                if type(value) is not int or not minimum <= value <= maximum:
                    raise ValueError
            if self.max_discovery_window < self.batch_size:
                raise ValueError
            for value in (
                self.discovery_interval,
                self.idle_seconds,
                self.max_idle_seconds,
                self.refusal_retry_seconds,
                self.refresh_interval,
            ):
                if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                    raise ValueError
            if self.max_idle_seconds < self.idle_seconds:
                raise ValueError
            for record_type, version in self.processor_versions.items():
                if (
                    not isinstance(record_type, str)
                    or not isinstance(version, str)
                    or execute_processing_job.PROCESSOR_VERSIONS.get(record_type) != version
                ):
                    raise ValueError
            object.__setattr__(
                self, "processor_versions", MappingProxyType(dict(self.processor_versions))
            )
            object.__setattr__(self, "store_path", Path(self.store_path))
        except ValueError, TypeError, AttributeError, OverflowError:
            raise ValueError("invalid worker configuration") from None

    @classmethod
    def from_file(cls, path: str | Path) -> WorkerSettings:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if (
                type(data) is not dict
                or type(data.get("store_path")) is not str
                or not data["store_path"]
            ):
                raise ValueError
            return cls(**data)
        except OSError, UnicodeError, ValueError, TypeError:
            raise ValueError("invalid worker configuration") from None


class Worker:
    """One synchronous lease loop with injectable time, wait, stop, and handlers.

    With no handler, this low-level seam skips claims. Likewise it requests no
    summary refresh without a refresh_requester, and claims none without a
    refresh_handler. The command always builds the governed callables with its own
    writer and clock. Each handler receives its lease outside the writer executor
    and all locks. It owns the lease lifecycle, outcomes, and failure
    classification. An unexpected handler exception is logged without its text;
    its lease is left untouched for the governed expiry/recovery path.
    """

    def __init__(
        self,
        writer: PortalWriter,
        settings: WorkerSettings,
        *,
        handler: Callable[[Lease], object] | None = None,
        refresh_requester: Callable[[], refresh_summary_state.RequestResult] | None = None,
        refresh_handler: Callable[[RefreshLease], object] | None = None,
        worker_id: str | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),  # noqa: UP017  # Preserve the published timezone binding and attribute lookup.
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], object] | None = None,
        stop: threading.Event | None = None,
    ) -> None:
        self.writer, self.settings, self.handler = writer, settings, handler
        self.refresh_requester, self.refresh_handler = refresh_requester, refresh_handler
        self.worker_id = worker_id if worker_id is not None else f"portal-worker-{uuid4()}"
        if not isinstance(self.worker_id, str) or not self.worker_id:
            raise ValueError("invalid worker identity")
        self.clock, self.monotonic = clock, monotonic
        self.stop = stop if stop is not None else threading.Event()
        self.sleep = sleep if sleep is not None else self.stop.wait
        self._retry_records: list[int] = []
        self._retryable = False
        self._refusers: dict[str, dict[object, float]] = {
            stage: {} for stage in ("index", "selection", "processing")
        }
        self._retry_first: set[str] = set()
        self._saturation_logged: set[str] = set()
        # A discovery stage has a backlog when its latest read found a full batch of
        # untried items, and the last batch that tried any of those made progress.
        self._plentiful: dict[str, bool] = {}
        self._moving: dict[str, bool] = {}
        self._request_due = False
        self._request_not_before = float("-inf")
        self._next_refresh = float("-inf")

    def _attempt(self, stage, operation):
        try:
            return operation()
        except (StoreRetryable, ReconcileRetryable) as error:
            self._retryable = True
            failure = (
                error.failure
                if error.failure in store_module.FAILURES | {"evidence-moved"}
                else "unknown"
            )
            LOG.warning("worker %s retryable: %s", stage, failure)
        except (StoreRefusal, ReconcileRefusal) as error:
            failure = error.failure if error.failure in store_module.FAILURES else "unknown"
            LOG.warning("worker %s refused: %s", stage, failure)
        except Exception:
            # No exception text, traceback, values, positions, or identities.
            LOG.error("worker %s unexpected failure", stage)
        return None

    def _discover(self, stage, operation, key):
        remembered = self._refusers[stage]
        window = min(self.settings.batch_size + len(remembered), self.settings.max_discovery_window)
        items = self._attempt(
            f"{stage}-discovery", lambda: self._read(lambda view: operation(view, window))
        )
        if items is None:
            return ()
        by_key = {key(item): item for item in items}
        # Drop keys no longer in the bounded prefix (including completed work).
        for identity in tuple(remembered):
            if identity not in by_key:
                del remembered[identity]
        fresh = [item for identity, item in by_key.items() if identity not in remembered]
        self._plentiful[stage] = len(fresh) >= self.settings.batch_size
        now = self.monotonic()
        due = [by_key[identity] for identity, retry_at in remembered.items() if retry_at <= now]
        # Alternate priority when both kinds exist: neither sustained arrivals
        # nor already-due refusers may monopolize a one-item stage batch.
        candidates = due + fresh if stage in self._retry_first else fresh + due
        if fresh and due:
            self._retry_first.symmetric_difference_update({stage})
        return candidates[: self.settings.batch_size]

    def _batch(self, stage, items, key, operation, *, discovery_stage) -> None:
        remembered = self._refusers[discovery_stage]
        capacity = self.settings.max_discovery_window - self.settings.batch_size
        tried_fresh = progressed = False
        for item in items[: self.settings.batch_size]:
            if self.stop.is_set():
                break
            identity = key(item)
            # Operations may return None on success; distinguish that from the
            # exception path in _attempt without changing their interfaces.
            succeeded = self._attempt(stage, lambda: (operation(item), True)[1])  # noqa: B023  # _attempt invokes this callback synchronously before the loop advances.
            was_remembered = identity in remembered
            remembered.pop(identity, None)
            tried_fresh = tried_fresh or not was_remembered
            if succeeded:
                progressed = True
                continue
            if was_remembered or len(remembered) < capacity:
                # Reinsert at the end so due retries rotate fairly too.
                remembered[identity] = self.monotonic() + self.settings.refusal_retry_seconds
            elif discovery_stage not in self._saturation_logged:
                LOG.warning("worker %s discovery window saturated", stage)
                self._saturation_logged.add(discovery_stage)
        # A batch spent on due retries alone says nothing about the work behind them.
        if tried_fresh:
            self._moving[discovery_stage] = progressed

    def _read(self, operation):
        with self.writer.store.read() as view:
            return operation(view)

    def _index(self, item) -> None:
        if item.projection is None:
            entry = RetractionEntry(item.position)
        else:
            envelope = decode_envelope(
                item.projection, item.record_type, item.projection_schema_version
            )
            if isinstance(envelope, Quarantine):
                self.writer.run(
                    lambda store: store.quarantine_item(
                        item.position, envelope.reason, envelope.pointer, self.clock()
                    )
                )
                return
            entry = ProjectionEntry(
                item.position,
                envelope.source_system_kind,
                envelope.origin,
                envelope.source_identity,
                envelope.last_modified_time,
            )
        # One item per call isolates a refusal without dropping its neighbors.
        self.writer.run(lambda store: store.index_items((entry,), self.clock()))

    def _reconcile(self, record_id: int) -> None:
        try:
            self.writer.run(lambda store: reconcile(store, record_id, self.clock()))
        except ReconcileRetryable as error:
            if error.failure == "evidence-moved":
                self._retry_records.append(record_id)
            raise

    def _run_jobs(self, stages, limit, claim, handle) -> int:
        """Claim and run up to limit jobs, one lease at a time; return leases dispatched."""
        claim_stage, handler_stage = stages
        claimed = 0
        while claimed < limit and not self.stop.is_set():
            lease = self._attempt(claim_stage, lambda: self.writer.run(claim))
            if lease is None:
                break
            claimed += 1
            self._attempt(handler_stage, lambda: handle(lease))  # noqa: B023  # _attempt invokes this callback synchronously before the loop advances.
        return claimed

    def _request(self) -> bool:
        """Run one request pass; return whether it found any change or policy."""
        try:
            result = self.refresh_requester()  # ty: ignore[not-callable]  # Called only when a requester was given.
            self._request_due, found = result.more, result.source != "none"
        except StoreRetryable:
            raise
        except Exception:
            # The same policy or page fails again, so it waits like any other refuser.
            self._request_not_before = self.monotonic() + self.settings.refusal_retry_seconds
            raise
        return found

    def _refresh(self) -> int:
        """Request refreshes, then run some; return the passes and jobs that found work.

        Requesting first lets the store combine repeated requests for one day.
        """
        work = 0
        if self.refresh_requester is not None:
            while (
                work < MAX_REQUEST_PASSES
                and self._request_due
                and self.monotonic() >= self._request_not_before
                and not self.stop.is_set()
                and self._attempt("refresh-request", self._request)
            ):
                work += 1
        if self.refresh_handler is not None:
            work += self._run_jobs(
                ("refresh-claim", "refresh-handler"),
                self.settings.refresh_batch_size,
                lambda store: store.claim_summary_refresh(
                    self.worker_id, self.settings.refresh_lease_seconds, self.clock()
                ),
                lambda lease: self.refresh_handler(lease),  # ty: ignore[not-callable]  # The outer guard applies.
            )
        return work

    def cycle(self, *, discover: bool) -> int:
        """Give each available stage a bounded turn; return how much work was found.

        Work is each lease dispatched, and each request pass that found something.
        """
        self._retryable = False
        limit = self.settings.batch_size
        if discover and not self.stop.is_set():
            items = self._discover(
                "index",
                lambda view, window: view.items_awaiting_index(window),
                lambda item: item.position,
            )
            self._batch(
                "index", items, lambda item: item.position, self._index, discovery_stage="index"
            )

        records = self._retry_records
        self._retry_records = []
        if discover and not self.stop.is_set():
            found = self._discover(
                "selection",
                lambda view, window: view.records_awaiting_selection(window),
                lambda record_id: record_id,
            )
            # Discovery gets first choice of the bounded turn; evidence-moved
            # retries fill spare slots. Any remainder stays discoverable in
            # the store, keeping the in-memory retry list bounded too.
            pending = list(dict.fromkeys(list(found) + records))
            records = pending[:limit]
        self._batch(
            "reconcile",
            records,
            lambda record_id: record_id,
            self._reconcile,
            discovery_stage="selection",
        )

        if discover and not self.stop.is_set():
            selections = self._discover(
                "processing",
                lambda view, window: view.selections_awaiting_processing(
                    self.settings.processor_versions, window
                ),
                lambda selection: selection.record_id,
            )
            self._batch(
                "enqueue",
                selections or (),
                lambda selection: selection.record_id,
                lambda selection: self.writer.run(
                    lambda store: store.enqueue_processing(
                        selection.record_id,
                        selection.selection_id,
                        selection.processor_version,
                        self.settings.max_attempts,
                        self.clock(),
                    )
                ),
                discovery_stage="processing",
            )

        claimed = 0
        if self.handler is not None:
            claimed = self._run_jobs(
                ("claim", "handler"),
                self.settings.claim_batch_size,
                lambda store: store.claim_processing_job(
                    self.worker_id, self.settings.lease_seconds, self.clock()
                ),
                lambda lease: self.handler(lease),  # ty: ignore[not-callable]  # The outer handler guard applies; preserve handler lookup inside _attempt.
            )

        # Anything above can record an evidence change, and other processes record
        # policies, so each discovery pass looks for those too. Idle cycles do not.
        if discover or records or claimed:
            self._request_due = True
        # The claim queue runs dry between discovery passes of an import, so a stage
        # with more work waiting is a backlog as well.
        backlog = claimed == self.settings.claim_batch_size or any(
            plentiful and self._moving.get(stage, False)
            for stage, plentiful in self._plentiful.items()
        )
        refreshed = 0
        if not backlog or self.monotonic() >= self._next_refresh:
            refreshed = self._refresh()
            # Counted from the end, so a slow turn still leaves processing a full interval.
            self._next_refresh = self.monotonic() + self.settings.refresh_interval
        return claimed + refreshed

    def run(self, *, max_cycles: int | None = None) -> None:
        """Run until stopped; max_cycles is a bounded synthetic/supervision seam."""
        if max_cycles is not None and (type(max_cycles) is not int or max_cycles < 0):
            raise ValueError("invalid cycle bound")
        next_discovery = float("-inf")
        idle_delay = self.settings.idle_seconds
        cycles = 0
        while not self.stop.is_set() and (max_cycles is None or cycles < max_cycles):
            discover = self.monotonic() >= next_discovery
            if discover:
                next_discovery = self.monotonic() + self.settings.discovery_interval
            worked = self.cycle(discover=discover)
            cycles += 1
            if self.stop.is_set() or (max_cycles is not None and cycles >= max_cycles):
                break
            if not worked or self._retryable:
                # Retry backoff remains positive even when a slow cycle has
                # passed the discovery deadline. Only idle waits are capped.
                delay = (
                    idle_delay
                    if self._retryable
                    else min(idle_delay, max(0.0, next_discovery - self.monotonic()))
                )
                self.sleep(delay)
                idle_delay = min(idle_delay * 2, self.settings.max_idle_seconds)
            else:
                idle_delay = self.settings.idle_seconds


def main(
    argv: list[str] | None = None,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),  # noqa: UP017  # Preserve the published timezone binding and attribute lookup.
) -> int:
    parser = argparse.ArgumentParser(
        prog="portal-worker", description="Run the supervised Portal lease worker"
    )
    parser.add_argument("--config", required=True, help="Path to the worker JSON configuration")
    parser.add_argument("--max-cycles", type=int, help="Exit after this many bounded cycles")
    args = parser.parse_args(argv)
    if args.max_cycles is not None and args.max_cycles < 0:
        parser.error("--max-cycles must be non-negative")
    try:
        settings = WorkerSettings.from_file(args.config)
    except ValueError:
        LOG.error("invalid worker configuration")
        return 1

    stop = threading.Event()
    previous = {
        sig: signal.signal(sig, lambda *_: stop.set()) for sig in (signal.SIGINT, signal.SIGTERM)
    }
    try:
        writer = generation = None
        try:
            # Startup retryables back off too, without disclosing filesystem errors.
            while generation is None:
                if stop.is_set():
                    return 0
                try:
                    if writer is None:
                        writer = PortalWriter(
                            settings.store_path, reserve_bytes=settings.reserve_bytes, role="worker"
                        )
                    else:
                        # The whole published map, whatever processor_versions discovers:
                        # summaries need every modeled type. Repeating it changes nothing.
                        generation = writer.run(
                            lambda store: store.register_processor_generation(
                                execute_processing_job.PROCESSOR_VERSIONS, clock()
                            )
                        )
                except StoreRetryable:
                    LOG.warning("worker startup retryable")
                    stop.wait(settings.idle_seconds)
                except StoreRefusal, PortalWriterBusy, OSError:
                    LOG.error("worker startup refused")
                    return 1
            Worker(
                writer,  # ty: ignore[invalid-argument-type]  # A generation is registered only through an open writer.
                settings,
                handler=execute_processing_job.make_job_handler(writer, clock=clock),
                refresh_requester=refresh_summary_state.make_refresh_requester(
                    writer, generation.generation_id, clock=clock
                ),
                refresh_handler=refresh_summary_state.make_refresh_handler(writer, clock=clock),
                clock=clock,
                stop=stop,
            ).run(max_cycles=args.max_cycles)
        finally:
            if writer is not None:
                writer.close()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    return 0
