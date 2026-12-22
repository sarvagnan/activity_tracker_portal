"""Worker refresh scheduling with real stores, the governed units, and synthetic records.

Times come from the injected clocks. Each processed record and each refreshed day costs a
little synthetic time, as real ones do.
"""

import json
import signal
import threading
import unittest
from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

from test_worker import NOW, PV, VECTORS, WorkerCase

from activity_tracker_portal import (
    derive_daily_steps,
    ingress,
    refresh_summary_state,
    worker,
)
from activity_tracker_portal import execute_processing_job as execution
from activity_tracker_portal import operational_store as store_module
from activity_tracker_portal.operational_store import (
    BatchItem,
    OriginKey,
    StoreRefusal,
    StoreRetryable,
    SummaryKey,
    SummaryTarget,
)
from activity_tracker_portal.reconcile_source_record import ReconcileRetryable
from activity_tracker_portal.refresh_summary_state import RequestResult

STORE = store_module.OperationalStore
STEPS, HEART, SLEEP, WEIGHT = "daily-steps", "heart-rate-summary", "sleep-summary", "weight-series"
TYPES = {STEPS: "steps", HEART: "heart-rate", SLEEP: "sleep-session", WEIGHT: "weight"}
A, B = "org.example.synthetic-origin-marker.a", "org.example.synthetic-origin-marker.b"
FIRST_DAY = date(2026, 3, 1)
NEVER = 1e9
LOGGER = "activity_tracker_portal.worker"


def at(day: date, minute: int) -> str:
    return f"{day.isoformat()}T{minute // 60:02d}:{minute % 60:02d}:00Z"


def record(
    record_type: str,
    identity: str,
    day: date,
    *,
    origin: str = A,
    minute: int = 480,
    edit: int = 0,
    **fields: Any,
) -> BatchItem:
    """One synthetic record that starts at the minute of the UTC day and lasts one minute."""
    vector = next(item for item in VECTORS if item["name"] == f"{record_type}-maximal")
    value = json.loads(vector["bytes"])
    value["metadata"]["id"] = f"synthetic-identity-marker-{identity}"
    value["metadata"]["data_origin"]["package_name"] = origin
    modified = NOW + timedelta(seconds=edit)
    value["metadata"]["last_modified_time"] = modified.strftime("%Y-%m-%dT%H:%M:%SZ")
    zone = "+00:00"
    if record_type == "weight":
        shape: dict[str, Any] = {"time": at(day, minute), "zone_offset": zone}
    else:
        shape = {
            "start_time": at(day, minute),
            "end_time": at(day, minute + 1),
            "start_zone_offset": zone,
            "end_zone_offset": zone,
        }
        if record_type == "heart-rate":
            shape["samples"] = [{"time": at(day, minute), "beats_per_minute": 64}]
        elif record_type == "sleep-session":
            shape["stages"] = []
    value["record"].update(shape | fields)
    return BatchItem(projection=json.dumps(value).encode())


def steps(identity: str, day: date, count: int, **options: Any) -> BatchItem:
    return record("steps", identity, day, count=count, **options)


def day_after(number: int) -> date:
    return FIRST_DAY + timedelta(days=number)


class RefreshCase(WorkerCase):
    """A worker loop with the governed callables, and a log of when each refresh step ran."""

    job_seconds = 0.01
    refresh_seconds = 0.1

    def setUp(self) -> None:
        super().setUp()
        # These tests simulate hours of commits and no power loss, so none waits for the disk.
        connection = self.writer.store._connection
        self.writer.run(lambda _: connection.execute("PRAGMA synchronous = OFF"))
        self.generation = self.register()
        self.requests: list[tuple[float, RequestResult]] = []
        self.refreshes: list[tuple[float, SummaryKey, Any]] = []

    def register(self) -> int:
        return self.writer.run(
            lambda store: store.register_processor_generation(
                execution.PROCESSOR_VERSIONS, self.time.clock()
            )
        ).generation_id

    def refreshing_loop(self, **options: Any) -> worker.Worker:
        process = execution.make_job_handler(self.writer, clock=self.time.clock)
        request = refresh_summary_state.make_refresh_requester(
            self.writer, self.generation, clock=self.time.clock
        )
        refresh = refresh_summary_state.make_refresh_handler(self.writer, clock=self.time.clock)

        def handler(lease):
            process(lease)
            self.time.elapsed += self.job_seconds

        def requester():
            result = request()
            self.requests.append((self.time.elapsed, result))
            return result

        def refresh_handler(lease):
            result = refresh(lease)
            self.refreshes.append((self.time.elapsed, lease.key, result))
            self.time.elapsed += self.refresh_seconds
            return result

        callables = {
            "handler": handler,
            "refresh_requester": requester,
            "refresh_handler": refresh_handler,
        }
        return self.loop(**(callables | options))

    def run_until(self, loop: worker.Worker, elapsed: float) -> None:
        """Run whole cycles until the injected clock reaches the time."""
        stop, wait = loop.stop, loop.sleep
        cycle = loop.cycle

        def timed(*, discover: bool) -> int:
            worked = cycle(discover=discover)
            if self.time.elapsed >= elapsed:
                stop.set()
            return worked

        def sleep(seconds: float) -> None:
            wait(seconds)
            if self.time.elapsed >= elapsed:
                stop.set()

        with patch.object(loop, "cycle", timed), patch.object(loop, "sleep", sleep):
            loop.run(max_cycles=100_000)
        self.assertGreaterEqual(self.time.elapsed, elapsed)
        stop.clear()

    def queue(self, *days: date, attempts: int = 3) -> None:
        """Queue Steps refreshes directly, with no evidence change behind them."""
        keys = tuple(SummaryKey(STEPS, "steps", day) for day in days)
        self.writer.run(
            lambda store: store.request_summary_refresh(
                keys, SummaryTarget(self.generation, 0), attempts, self.time.clock()
            )
        )

    def settle_first_batch(self) -> None:
        """Process and refresh one Steps record, so later days have a processed position."""
        self.archive(steps("first", day_after(60), 1))
        self.refreshing_loop().run(max_cycles=2)
        self.assertEqual(self.total(day_after(60)), 1)
        self.requests.clear()
        self.refreshes.clear()
        self.time.waits.clear()

    def summaries(self, measure: str, day: date) -> tuple[Any, ...]:
        with self.writer.store.read() as view:
            return view.summaries(SummaryKey(measure, TYPES[measure], day))

    def newest(self, measure: str, day: date) -> Any:
        """The candidate a reader takes: the highest policy horizon, then the newest."""
        found = self.summaries(measure, day)
        self.assertTrue(found, "the day has no candidate")
        return max(found, key=lambda item: (item.target.policy_horizon, item.summary_id))

    def total(self, day: date) -> int:
        return json.loads(self.newest(STEPS, day).body_bytes)["steps"]

    def counts(self) -> store_module.RefreshCounts:
        with self.writer.store.read() as view:
            return view.refresh_counts(self.time.clock())

    def refresh_job(self, job_id: int) -> Any:
        with self.writer.store.read() as view:
            return view.summary_refresh_job(job_id)

    def refreshed_days(self) -> list[date]:
        return [key.local_date for _, key, _ in self.refreshes]


class CommandTests(RefreshCase):
    def command(self, cycles: int, **options: Any) -> int:
        path = self.path.with_suffix(".json")
        path.write_text(json.dumps({"store_path": str(self.path), "reserve_bytes": 0, **options}))
        return worker.main(
            ["--config", str(path), "--max-cycles", str(cycles)], clock=self.time.clock
        )

    def reopen(self) -> None:
        """Take the worker role again, which fails if the command still holds it."""
        self.writer = ingress.PortalWriter(self.path, reserve_bytes=0, role="worker")
        self.addCleanup(self.writer.close)

    def test_command_turns_batches_of_every_measure_into_candidates(self):
        day = day_after(10)
        self.archive(steps("s1", day, 100), steps("s2", day, 23, minute=600))
        for record_type in ("heart-rate", "sleep-session", "weight"):
            self.archive(record(record_type, record_type, day), record_type=record_type)
        self.writer.close()
        # Five records in the first cycle; then twelve days, ten to a turn.
        self.assertEqual(self.command(3), 0)
        self.reopen()
        self.assertEqual(self.total(day), 123)
        for measure in TYPES:
            self.assertEqual(self.newest(measure, day).primary_state, "measured")
        counts = self.counts()
        self.assertEqual((counts.summaries, counts.jobs_completed), (12, 12))
        self.assertEqual((counts.jobs_ready, counts.evidence_changes_pending), (0, 0))

    def test_restart_keeps_the_generation_and_finishes_queued_refreshes(self):
        # The command registers the generation itself, on a store that has none.
        days = [day_after(number) for number in range(7)]
        self.archive(*(steps(str(day), day, 5) for day in days))
        self.writer.close()
        options = {"refresh_batch_size": 3, "processor_versions": {"steps": PV}}
        for finished in (3, 6, 7, 7):
            self.assertEqual(self.command(1, **options), 0)
            self.reopen()
            self.assertEqual(self.counts().summaries, finished)
            with self.writer.store.read() as view:
                (generation,) = view.processor_generations()
            self.assertEqual(dict(generation.manifest), execution.PROCESSOR_VERSIONS)
            self.writer.close()
        self.reopen()
        self.assertEqual([self.total(day) for day in days], [5] * 7)

    def test_startup_registration_retries_after_a_retryable_failure(self):
        self.writer.close()
        original = STORE.register_processor_generation
        times = []

        def register(store, manifest, moment):
            times.append(moment)
            if len(times) < 3:
                raise StoreRetryable("store-busy")
            return original(store, manifest, moment)

        with (
            patch.object(
                STORE, "register_processor_generation", autospec=True, side_effect=register
            ),
            patch.object(worker, "PortalWriter", wraps=ingress.PortalWriter) as writers,
            self.assertLogs(worker.LOG, level="WARNING") as logs,
        ):
            self.assertEqual(self.command(1, idle_seconds=0.001), 0)
        self.assertEqual(times, [NOW] * 3)
        self.assertEqual(writers.call_count, 1, "the open writer is kept while it retries")
        self.assertEqual(logs.output, [f"WARNING:{LOGGER}:worker startup retryable"] * 2)
        self.reopen()

    def test_startup_registration_is_interrupted_by_a_signal(self):
        self.writer.close()
        main_thread = threading.main_thread().ident
        assert main_thread is not None

        def register(*args):
            signal.pthread_kill(main_thread, signal.SIGTERM)
            raise StoreRetryable("store-busy")

        before = signal.getsignal(signal.SIGTERM)
        with (
            patch.object(STORE, "register_processor_generation", side_effect=register) as calls,
            patch.object(worker, "Worker") as loop,
            self.assertLogs(worker.LOG, level="WARNING"),
        ):
            # A wait that ignored the signal would last an hour.
            self.assertEqual(self.command(1, idle_seconds=3600, max_idle_seconds=3600), 0)
        self.assertEqual(calls.call_count, 1)
        loop.assert_not_called()
        self.assertIs(signal.getsignal(signal.SIGTERM), before)
        self.reopen()

    def test_refused_startup_registration_ends_the_command(self):
        self.writer.close()
        with (
            patch.object(
                STORE,
                "register_processor_generation",
                side_effect=StoreRefusal("synthetic-health-marker"),
            ),
            patch.object(worker, "Worker") as loop,
            self.assertLogs(worker.LOG, level="WARNING") as logs,
        ):
            self.assertEqual(self.command(1), 1)
        loop.assert_not_called()
        self.assertEqual(logs.output, [f"ERROR:{LOGGER}:worker startup refused"])
        self.assertTrue(all(item.exc_info is None for item in logs.records))
        self.reopen()


class RefreshLoopTests(RefreshCase):
    def test_correction_and_new_policy_update_their_days(self):
        one, two, other = day_after(1), day_after(2), day_after(9)
        self.archive(
            *(
                steps(f"{day}{origin[-1]}", day, count, origin=origin)
                for day in (one, two, other)
                for origin, count in ((A, 10), (B, 7))
            )
        )
        loop = self.refreshing_loop()
        loop.run(max_cycles=2)
        for day in (one, two, other):
            self.assertEqual(self.newest(STEPS, day).primary_state, "unresolved")
        # Another process records the policy; the next discovery pass makes the worker look.
        self.writer.run(
            lambda store: store.record_source_selection_policy(
                STEPS,
                "steps",
                (OriginKey("health-connect", A),),
                one,
                two,
                (),
                self.time.clock(),
            )
        )
        self.run_until(loop, self.time.elapsed + 40)
        self.assertEqual((self.total(one), self.total(two)), (10, 10))
        self.assertEqual(self.newest(STEPS, other).primary_state, "unresolved")
        # The correction moves a record from one day to the other.
        self.archive(steps(f"{one}a", two, 500, minute=600, edit=1), change=True)
        self.run_until(loop, self.time.elapsed + 40)
        self.assertEqual(self.newest(STEPS, one).primary_state, "missing")
        self.assertEqual(self.total(two), 510)
        self.assertEqual(len(self.summaries(STEPS, other)), 1)
        self.assertEqual(self.counts().evidence_changes_pending, 0)

    def test_idle_cycles_claim_refreshes_but_do_not_look_for_changes(self):
        self.settle_first_batch()
        start = self.time.elapsed
        with patch.object(
            STORE, "claim_summary_refresh", autospec=True, side_effect=STORE.claim_summary_refresh
        ) as claims:
            self.refreshing_loop(settings=replace(self.settings, max_idle_seconds=4)).run(
                max_cycles=11
            )
        self.assertEqual(claims.call_count, 11)
        self.assertEqual([moment - start for moment, _ in self.requests], [0, 30])
        self.assertTrue(all(result.source == "none" for _, result in self.requests))
        self.assertEqual(self.time.waits, [1, 2, 4, 4, 4, 4, 4, 4, 3, 4])

    def test_reconcile_retry_between_discovery_passes_requests_its_day(self):
        self.settle_first_batch()
        day = day_after(1)
        self.archive(steps("gone", day, 4))
        loop = self.refreshing_loop()
        loop.run(max_cycles=2)
        self.archive(BatchItem(retracted_identity="synthetic-identity-marker-gone"), change=True)
        original, calls = worker.reconcile, []

        def reconcile(*args):
            calls.append(self.time.elapsed)
            if len(calls) == 1:
                raise ReconcileRetryable("evidence-moved")
            return original(*args)

        with (
            patch.object(worker, "reconcile", side_effect=reconcile),
            self.assertLogs(worker.LOG, level="WARNING"),
        ):
            loop.run(max_cycles=2)
        self.assertEqual(calls[1] - calls[0], 1, "the retry ran before the next discovery pass")
        self.assertEqual(self.newest(STEPS, day).primary_state, "missing")

    def test_refresh_leases_outlast_a_dense_day(self):
        self.settle_first_batch()
        self.queue(day_after(1), day_after(2))
        leases = []
        loop = self.refreshing_loop(refresh_handler=leases.append)
        loop.cycle(discover=False)
        self.assertEqual(
            [lease.expires_at - self.time.clock() for lease in leases], [timedelta(minutes=5)] * 2
        )
        self.assertEqual({lease.owner for lease in leases}, {loop.worker_id})
        self.assertGreater(worker.WorkerSettings(self.path, 0).refresh_lease_seconds, 30)

    def test_each_turn_bounds_its_request_passes_and_still_refreshes(self):
        self.settle_first_batch()
        self.queue(*(day_after(number) for number in range(5)))
        passes = []

        def requester():
            passes.append(self.time.elapsed)
            return RequestResult("evidence", 1, 0, True)

        loop = self.refreshing_loop(
            settings=replace(self.settings, refresh_batch_size=2), refresh_requester=requester
        )
        # The passes that found work and both jobs count; the rest waits for the next turn.
        self.assertEqual(loop.cycle(discover=True), worker.MAX_REQUEST_PASSES + 2)
        self.assertEqual((len(passes), len(self.refreshes)), (worker.MAX_REQUEST_PASSES, 2))
        loop.cycle(discover=False)
        self.assertEqual((len(passes), len(self.refreshes)), (worker.MAX_REQUEST_PASSES * 2, 4))

    def test_omitted_callables_leave_the_store_without_refresh_work(self):
        self.archive(steps("s", day_after(1), 5))
        self.queue(day_after(3))
        with (
            patch.object(STORE, "claim_summary_refresh", side_effect=AssertionError("claim")),
            patch.object(STORE, "request_summary_refresh", side_effect=AssertionError("request")),
            patch.object(
                store_module.StoreView, "evidence_changes", side_effect=AssertionError("read")
            ),
        ):
            self.refreshing_loop(refresh_requester=None, refresh_handler=None).run(max_cycles=4)
        self.assertEqual(self.time.waits, [1, 2])
        counts = self.counts()
        self.assertEqual((counts.summaries, counts.jobs_ready), (0, 1))


class BacklogTests(RefreshCase):
    """Requirement A: processing goes first, and refreshes still get a regular turn."""

    def turns(self) -> list[float]:
        """When each group of refreshes began; those of one drain are under a second apart."""
        starts: list[float] = []
        last = float("-inf")
        for moment, _, _ in self.refreshes:
            if moment - last > 1:
                starts.append(moment)
            last = moment
        return starts

    def run_import(self, refresh_interval: float) -> int:
        """Import 90 records of eight days in turn, three to each of 30 discovery passes.

        Return the number of candidates stored, once every day is right.
        """
        expected: Counter[date] = Counter()
        items = []
        for number in range(90):
            day = day_after(number % 8)
            expected[day] += number
            items.append(steps(str(number), day, number, minute=number))
        for first in range(0, len(items), 6):
            self.archive(*items[first : first + 6])
        settings = replace(
            self.settings, batch_size=3, idle_seconds=10, refresh_interval=refresh_interval
        )
        self.run_until(self.refreshing_loop(settings=settings), 30 * 30 + 900)
        counts = self.counts()
        self.assertEqual(
            (counts.jobs_ready, counts.jobs_delayed, counts.jobs_leased, counts.jobs_failed),
            (0, 0, 0, 0),
        )
        self.assertEqual(counts.evidence_changes_pending, 0)
        self.assertEqual({day: self.total(day) for day in expected}, dict(expected))
        return counts.summaries

    def test_long_import_refreshes_its_days_once_an_interval(self):
        candidates = self.run_import(200)
        turns = self.turns()
        # One turn at the start, one an interval during the import, and one after it.
        self.assertEqual(len(turns), 6)
        for earlier, later in zip(turns[:-2], turns[1:-1], strict=True):
            self.assertGreaterEqual(later - earlier, 200)
            self.assertLessEqual(later - earlier, 230, "late by at most one idle wait")
        self.assertAlmostEqual(turns[-1], 30 * 30, delta=1)
        self.assertLessEqual(candidates, 8 * len(turns))

    def test_without_the_backlog_rule_an_import_recalculates_days_for_every_record(self):
        # An interval of almost nothing gives the schedule that has no backlog rule.
        self.assertGreaterEqual(self.run_import(1e-9), 85)

    def test_discovery_backlog_alone_postpones_refreshes(self):
        self.settle_first_batch()
        self.archive(*(steps(str(number), day_after(number), 5) for number in range(8)))
        loop = self.refreshing_loop(
            settings=replace(self.settings, batch_size=2, refresh_interval=NEVER)
        )
        loop.cycle(discover=False)  # Uses the turn that a new worker always has.
        for finished in (2, 4, 6, 8):
            self.assertEqual(loop.cycle(discover=True), 2)
            self.assertEqual(loop.cycle(discover=False), 0, "the claim queue is empty")
            self.assertEqual(self.refreshes, [])
            with self.writer.store.read() as view:
                self.assertEqual(
                    view.processing_counts(self.time.clock()).jobs_completed, finished + 1
                )
        # The next discovery pass finds nothing more, so the backlog is over.
        loop.cycle(discover=True)
        self.assertEqual(self.refreshed_days(), [day_after(number) for number in range(8)])

    def test_full_claim_turns_postpone_refreshes_until_the_interval(self):
        self.job_seconds = 1
        self.settle_first_batch()
        self.archive(*(steps(str(number), day_after(number), 5) for number in range(12)))
        loop = self.refreshing_loop(
            settings=replace(self.settings, claim_batch_size=2, refresh_interval=5)
        )
        loop.cycle(discover=False)
        start = self.time.elapsed
        loop.run(max_cycles=7)
        # Turns run at 6 s, after an interval, and at 12 s in full; the queue is then empty.
        self.assertEqual([round(moment - start) for moment in self.turns()], [6, 13])
        self.assertEqual(sorted(self.refreshed_days()), [day_after(number) for number in range(12)])

    def test_slow_refresh_turns_leave_processing_a_full_interval(self):
        self.settle_first_batch()
        self.job_seconds, self.refresh_seconds = 1, 50
        self.archive(*(steps(str(number), day_after(number), 5) for number in range(12)))
        self.queue(*(day_after(number) for number in range(20, 23)))
        settings = replace(
            self.settings, claim_batch_size=1, refresh_batch_size=1, refresh_interval=5
        )
        self.refreshing_loop(settings=settings).run(max_cycles=12)
        moments = [moment for moment, _, _ in self.refreshes]
        self.assertEqual(
            [later - earlier for earlier, later in zip(moments, moments[1:], strict=False)],
            [55, 55],
            "five jobs ran between the turns",
        )

    def test_persistent_refusers_alone_do_not_postpone_refreshes(self):
        self.settle_first_batch()
        self.archive(*(steps(f"bad{number}", day_after(40), 1) for number in range(5)))
        for window in (10_000, 2):  # Every refuser is remembered, or none of them can be.
            with (
                self.subTest(max_discovery_window=window),
                patch.object(STORE, "index_items", side_effect=StoreRefusal("source-key-invalid")),
                self.assertLogs(worker.LOG, level="WARNING"),
            ):
                loop = self.refreshing_loop(
                    settings=replace(
                        self.settings,
                        batch_size=2,
                        max_discovery_window=window,
                        refusal_retry_seconds=1,
                        refresh_interval=NEVER,
                    )
                )
                self.refreshes.clear()
                for number in range(6):
                    self.queue(day_after(number))
                    loop.cycle(discover=True)
                    self.assertEqual(len(self.refreshes), number + 1)
                    self.time.elapsed += 1

    def test_backlog_behind_refusers_still_postpones_refreshes(self):
        self.settle_first_batch()
        bad = self.archive(*(steps(f"bad{number}", day_after(40), 1) for number in range(2)))
        self.archive(*(steps(str(number), day_after(number), 5) for number in range(8)))
        original, indexed = STORE.index_items, []

        def index(store, entries, moment):
            if entries[0].position.sequence == bad.sequence:
                raise StoreRefusal("source-key-invalid")
            indexed.append(entries[0].position)
            return original(store, entries, moment)

        loop = self.refreshing_loop(
            settings=replace(
                self.settings, batch_size=2, refusal_retry_seconds=1, refresh_interval=NEVER
            )
        )
        with (
            patch.object(STORE, "index_items", autospec=True, side_effect=index),
            self.assertLogs(worker.LOG, level="WARNING"),
        ):
            # Batches of due refusers alternate with batches of new records.
            while len(indexed) < 8:
                loop.cycle(discover=True)
                self.assertEqual(self.refreshes, [])
                self.time.elapsed += 1
            loop.cycle(discover=True)
        self.assertEqual(self.refreshed_days(), [day_after(number) for number in range(8)])


class RefreshFaultTests(RefreshCase):
    def test_failing_jobs_in_a_row_do_not_block_a_valid_one(self):
        self.settle_first_batch()
        days = [day_after(number) for number in range(7)]
        self.queue(*days)
        original = derive_daily_steps.derive_daily_steps

        def derive(**facts):
            number = days.index(facts["local_date"])
            if number < 3:
                raise derive_daily_steps.DailyStepsFailure("daily-steps-input-invalid")
            if number < 6 and self.time.elapsed < 50:
                raise RuntimeError("synthetic-health-marker")
            return original(**facts)

        loop = self.refreshing_loop(settings=replace(self.settings, refresh_batch_size=2))
        with patch.object(derive_daily_steps, "derive_daily_steps", side_effect=derive):
            loop.run(max_cycles=4)
            self.assertEqual(self.time.waits, [], "failed jobs are work, so nothing idles")
            self.assertEqual(self.refreshed_days(), days)
            self.assertEqual(self.newest(STEPS, days[6]).primary_state, "missing")
            self.assertEqual(self.counts().jobs_delayed, 3)
            self.run_until(loop, self.time.elapsed + 100)
        self.assertEqual(self.refreshed_days(), days + days[3:6])
        self.assertTrue(all(moment >= 60 for moment, _, _ in self.refreshes[7:]))
        for day in days[3:6]:
            self.assertEqual(self.newest(STEPS, day).primary_state, "missing")
        self.assertEqual((self.counts().jobs_failed, self.counts().jobs_delayed), (3, 0))

    def test_unexpected_handler_errors_leave_their_leases_to_expire(self):
        self.settle_first_batch()
        days = [day_after(number) for number in range(4)]
        self.queue(*days)
        loop = self.refreshing_loop()
        original, failed = loop.refresh_handler, []
        assert original is not None

        def handler(lease):
            if len(failed) < 3:
                failed.append(lease.job_id)
                raise RuntimeError("synthetic-health-marker")
            return original(lease)

        loop.refresh_handler = handler
        start = self.time.elapsed
        with self.assertLogs(worker.LOG, level="WARNING") as logs:
            loop.run(max_cycles=1)
        self.assertEqual(self.refreshed_days(), days[3:])
        self.assertEqual(self.counts().jobs_leased, 3)
        self.assertEqual(
            logs.output, [f"ERROR:{LOGGER}:worker refresh-handler unexpected failure"] * 3
        )
        self.run_until(loop, start + 340)
        self.assertEqual(self.refreshed_days(), days[3:] + days[:3])
        self.assertGreaterEqual(self.refreshes[1][0] - start, 300)
        self.assertEqual(
            [attempt.result for attempt in self.refresh_job(failed[0]).history],
            ["lease-expired", "completed"],
        )

    def test_refused_request_pass_waits_while_queued_jobs_run_and_later_succeeds(self):
        self.settle_first_batch()
        for day, error, line in (
            (
                day_after(60),
                StoreRefusal("policy-unknown"),
                "WARNING:{}:worker refresh-request refused: policy-unknown",
            ),
            (
                day_after(61),
                RuntimeError("synthetic-health-marker"),
                "ERROR:{}:worker refresh-request unexpected failure",
            ),
        ):
            with self.subTest(error=type(error).__name__):
                self.requests.clear()
                self.refreshes.clear()
                original, calls = STORE.request_summary_refresh, []
                self.queue(*(day_after(number) for number in range(12)))
                self.writer.run(
                    lambda store, day=day: store.record_source_selection_policy(
                        STEPS,
                        "steps",
                        (OriginKey("health-connect", A),),
                        day,
                        day,
                        (),
                        self.time.clock(),
                    )
                )

                def request(store, *args, original=original, calls=calls, error=error, **options):
                    calls.append(self.time.elapsed)
                    if len(calls) < 4:
                        raise error
                    return original(store, *args, **options)

                loop = self.refreshing_loop()
                with (
                    patch.object(
                        STORE, "request_summary_refresh", autospec=True, side_effect=request
                    ),
                    self.assertLogs(worker.LOG, level="WARNING") as logs,
                ):
                    loop.run(max_cycles=2)
                    self.assertEqual(len(calls), 1)
                    self.assertEqual(
                        len(self.refreshes), 12, "queued jobs do not wait for the pass"
                    )
                    self.run_until(loop, self.time.elapsed + 260)
                gaps = [later - earlier for earlier, later in zip(calls, calls[1:4], strict=False)]
                self.assertTrue(all(60 <= gap <= 90 for gap in gaps), gaps)
                self.assertEqual(logs.output, [line.format(LOGGER)] * 3)
                self.assertEqual(self.requests[0][1].source, "policy")
                self.assertEqual(self.counts().policies_awaiting_refresh, 0)

    def test_retryable_failures_back_off_even_past_the_discovery_deadline(self):
        for number, (method, stage) in enumerate(
            (
                ("request_summary_refresh", "refresh-request"),
                ("claim_summary_refresh", "refresh-claim"),
                ("complete_summary_refresh", "refresh-handler"),
            )
        ):
            with self.subTest(stage=stage):
                day = day_after(number)
                self.archive(steps(stage, day, 5))
                self.time.waits.clear()
                original, calls = getattr(STORE, method), []

                def busy(store, *args, original=original, calls=calls, **options):
                    calls.append(self.time.elapsed)
                    if len(calls) == 1:
                        self.time.elapsed += 40
                        raise StoreRetryable("store-busy")
                    return original(store, *args, **options)

                loop = self.refreshing_loop(settings=replace(self.settings, idle_seconds=0.5))
                with (
                    patch.object(STORE, method, autospec=True, side_effect=busy),
                    patch.object(loop, "cycle", wraps=loop.cycle) as cycles,
                    self.assertLogs(worker.LOG, level="WARNING") as logs,
                ):
                    loop.run(max_cycles=2)
                    self.assertEqual(self.time.waits, [0.5])
                    self.assertEqual(
                        [call.kwargs["discover"] for call in cycles.call_args_list], [True, True]
                    )
                    if stage != "refresh-handler":  # Its lease must expire first.
                        self.assertEqual(calls[1] - calls[0], 40.5, "it waits for no refusal delay")
                    self.run_until(loop, self.time.elapsed + 330)
                self.assertEqual(
                    logs.output, [f"WARNING:{LOGGER}:worker {stage} retryable: store-busy"]
                )
                self.assertEqual(self.total(day), 5)

    def test_sustained_refreshes_do_not_starve_processing_or_discovery(self):
        self.settle_first_batch()
        self.refresh_seconds = 20
        self.queue(*(day_after(number) for number in range(20)))
        loop = self.refreshing_loop(settings=replace(self.settings, refresh_batch_size=2))
        processed = []
        original = loop.handler
        assert original is not None

        def handler(lease):
            processed.append(self.time.elapsed)
            return original(lease)

        loop.handler = handler
        discoveries, archived = [], []
        cycle = loop.cycle

        def arriving(*, discover):
            # A new record arrives before every cycle, each of which overruns the deadline.
            discoveries.append(discover)
            archived.append(self.time.elapsed)
            self.archive(steps(str(len(archived)), day_after(50), 1, minute=len(archived)))
            return cycle(discover=discover)

        with patch.object(loop, "cycle", arriving):
            loop.run(max_cycles=8)
        self.assertEqual(discoveries, [True] * 8)
        self.assertEqual(
            processed, archived, "each record was processed in the cycle it arrived in"
        )
        self.assertEqual(len(self.refreshes), 16)
        self.assertEqual(self.time.waits, [])

    def test_stop_between_request_passes_and_between_refresh_jobs(self):
        self.settle_first_batch()
        self.queue(day_after(1), day_after(2))
        stop = threading.Event()
        passes = []

        def requester():
            passes.append(self.time.elapsed)
            stop.set()
            return RequestResult("evidence", 1, 0, True)

        self.refreshing_loop(stop=stop, refresh_requester=requester).run()
        self.assertEqual((len(passes), self.refreshes), (1, []))
        stop.clear()
        loop = self.refreshing_loop(stop=stop)
        original = loop.refresh_handler
        assert original is not None
        loop.refresh_handler = lambda lease: (original(lease), stop.set())
        loop.run()
        self.assertEqual(self.refreshed_days(), [day_after(1)])
        self.assertEqual((self.counts().jobs_ready, self.counts().jobs_leased), (1, 0))

    def test_logs_carry_no_health_data(self):
        self.settle_first_batch()
        marker = "synthetic-health-marker"
        cases = 0
        for error, ending, level in (
            (StoreRefusal(marker), "refused: unknown", "WARNING"),
            (StoreRetryable(marker), "retryable: unknown", "WARNING"),
            (ValueError(marker), "unexpected failure", "ERROR"),
        ):
            for method, stage in (
                ("request_summary_refresh", "refresh-request"),
                ("claim_summary_refresh", "refresh-claim"),
                ("complete_summary_refresh", "refresh-handler"),
            ):
                with self.subTest(error=type(error).__name__, stage=stage):
                    cases += 1
                    self.archive(steps(str(cases), day_after(cases), 1))
                    with (
                        patch.object(STORE, method, side_effect=error),
                        self.assertLogs(worker.LOG, level="WARNING") as logs,
                    ):
                        self.refreshing_loop().run(max_cycles=1)
                    # Days left by an earlier failed request fail with this one.
                    self.assertEqual(
                        set(logs.output), {f"{level}:{LOGGER}:worker {stage} {ending}"}
                    )
                    self.assertTrue(all(item.exc_info is None for item in logs.records))


class RefreshSettingsTests(unittest.TestCase):
    def test_defaults_and_bounds(self):
        settings = worker.WorkerSettings(Path("synthetic.db"), 0)
        self.assertEqual(
            (
                settings.refresh_batch_size,
                settings.refresh_interval,
                settings.refresh_lease_seconds,
            ),
            (10, 300, 300),
        )
        for name, accepted, rejected in (
            ("refresh_batch_size", (1, 1000), (0, 1001, True, 1.0, None, "1")),
            ("refresh_lease_seconds", (31, 86400), (30, 86401, True, 31.0, None)),
            ("refresh_interval", (0.5, 86400), (0, -1, float("inf"), float("nan"), True, None)),
        ):
            for value in accepted:
                self.assertEqual(getattr(replace(settings, **{name: value}), name), value)
            for value in rejected:
                with (
                    self.subTest(name=name, value=value),
                    self.assertRaisesRegex(ValueError, "^invalid worker configuration$"),
                ):
                    replace(settings, **{name: value})


if __name__ == "__main__":
    unittest.main()
