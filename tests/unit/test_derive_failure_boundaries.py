"""Synthetic regressions for caller-raised derive failures and traceback privacy."""

import hashlib
import traceback
import unittest
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from typing import Any, cast
from unittest import mock
from zoneinfo import ZoneInfo

from activity_tracker_portal import (
    derive_daily_steps,
    derive_heart_rate_summary,
    derive_sleep_summary,
    derive_weight_series,
    summary_contract,
)

MARKER_TEXT = "synthetic-derive-private-marker-7314159"
UNITS = (
    (
        derive_daily_steps,
        derive_daily_steps.DailyStepsFailure,
        derive_daily_steps.derive_daily_steps,
        derive_daily_steps.PROCESSOR_VERSION,
    ),
    (
        derive_heart_rate_summary,
        derive_heart_rate_summary.HeartRateSummaryFailure,
        derive_heart_rate_summary.derive_heart_rate_summary,
        sorted(derive_heart_rate_summary.PROCESSOR_VERSIONS)[0],
    ),
    (
        derive_sleep_summary,
        derive_sleep_summary.SleepSummaryFailure,
        derive_sleep_summary.derive_sleep_summary,
        sorted(derive_sleep_summary.SUPPORTED_PROCESSOR_VERSIONS)[0],
    ),
    (
        derive_weight_series,
        derive_weight_series.WeightSeriesFailure,
        derive_weight_series.derive_weight_series,
        derive_weight_series.PROCESSOR_VERSION,
    ),
)


class NamedFailure(str):
    """A failure-name lookalike that also carries caller-owned data."""


class RaisingIterable:
    def __init__(self, failure_type, payload, stage):
        self.failure_type = failure_type
        self.payload = payload
        self.stage = stage

    def __iter__(self):
        if self.stage == "iter":
            raise self.failure_type(self.payload)
        return self

    def __next__(self):
        raise self.failure_type(self.payload)


def boundary_call(module, derive, processor_version, input_name, iterable):
    """Return the public operation and arguments, keeping caller data above it."""
    arguments = {"local_date": date(2026, 1, 15), "evidence": ()}
    if input_name == "window-evidence":
        arguments["evidence"] = iterable
        return module.evidence_window, arguments
    instant = datetime(2026, 1, 15, tzinfo=UTC)
    arguments.update(
        processor_version=processor_version,
        policies=(),
        positions=(summary_contract.DeliveryPosition("synthetic", 1, instant, instant),),
    )
    arguments[input_name] = iterable
    return derive, arguments


def valid_inputs(module, record_id=1, count=1, hour=7):
    """Minimal synthetic canonical facts, independent of the bound test helpers."""
    public, derive, version = next(
        (public, derive, version) for unit, public, derive, version in UNITS if unit is module
    )
    operation, arguments = boundary_call(module, derive, version, "evidence", ())
    day = arguments["local_date"]
    start = f"2026-01-15T{hour:02d}:00:00Z"
    end = f"2026-01-15T{hour + 1:02d}:00:00Z"

    def endpoint(text):
        return {"instant": text, "local_date": day.isoformat(), "applied_offset": "+00:00"}

    origin = ("synthetic", "synthetic-origin")
    if module is derive_heart_rate_summary:
        body = summary_contract._encode(
            {"samples": [{"time": start, "local_date": day.isoformat(), "beats_per_minute": 72}]}
        )
        outcome = module.Outcome(record_id, "revision", version, "none", day, day, body)
        item = module.RecordEvidence(
            record_id, record_id, *origin, "projection", outcome, False, outcome
        )
        policy = module.SelectionPolicy(1, (origin,), None, None)
    else:
        value = (
            {"count": count}
            if module is derive_daily_steps
            else {"stages": []}
            if module is derive_sleep_summary
            else {"weight_grams": 72500.0}
        )
        body = summary_contract._encode(value)
        temporal = (
            {"shape": "instant", "start": endpoint(start)}
            if module is derive_weight_series
            else {"shape": "interval", "start": endpoint(start), "end": endpoint(end)}
        )
        header = summary_contract._encode(
            {
                "record_type": module.RECORD_TYPE,
                "body_schema": {"record_type": module.RECORD_TYPE, "body_version": 1},
                "record_id": str(record_id),
                "selection_id": str(record_id),
                "source_system_kind": origin[0],
                "origin": origin[1],
                "processor_version": version,
                "policy_identity": "none",
                "body_sha256": hashlib.sha256(body).hexdigest(),
                "time": temporal,
            }
        )
        if module is derive_daily_steps:
            last = module.StepsRevision(record_id, record_id, version, "none", header, body)
            outcome = module.StepsOutcome(record_id, "revision", version, "none")
            item = module.StepsEvidence(
                record_id, *origin, record_id, "projection", outcome, False, last
            )
            policy = module.SelectionPolicy(
                1, module.MEASURE, module.RECORD_TYPE, (origin,), None, None
            )
        elif module is derive_sleep_summary:
            outcome = module.SleepOutcome(record_id, "revision", version, "none", header, body)
            item = module.SleepEvidence(
                record_id, *origin, record_id, "projection", outcome, False, outcome
            )
            policy = module.SelectionPolicy(1, (origin,), None, None)
        else:
            outcome = module.WeightOutcome(
                record_id, "revision", version, "none", module.RevisionBytes(header, body)
            )
            item = module.WeightEvidence(
                record_id, *origin, record_id, "projection", outcome, False, outcome
            )
            policy = module.SelectionPolicy(1, None, None, (origin,))
    arguments.update(evidence=(item,), policies=(policy,))
    return operation, arguments


class DeriveFailureBoundaryTests(unittest.TestCase):
    def assert_no_reachable_marker(self, failure, implementation_tb, marker, payload):
        # Deliberately omit caller frames and frame back-links: callers own their
        # inputs. Follow exception state and every implementation-frame local.
        pending = [failure]
        tb = implementation_tb
        while tb is not None:
            pending.extend(tb.tb_frame.f_locals.values())
            tb = tb.tb_next
        visited = set()
        while pending:
            value = pending.pop()
            self.assertIsNot(value, marker)
            self.assertIsNot(value, payload)
            if id(value) in visited:
                continue
            visited.add(id(value))
            if isinstance(value, dict):
                pending.extend(value.keys())
                pending.extend(value.values())
            elif isinstance(value, (tuple, list, set, frozenset)):
                pending.extend(value)
            if hasattr(value, "__dict__"):
                pending.append(vars(value))
            if isinstance(value, BaseException):
                pending.extend((value.args, value.__cause__, value.__context__))

    def assert_safe_failure(
        self, module, failure_type, operation, arguments, marker, payload, expected=None
    ):
        # Inspect while attached: unittest.assertRaises clears the traceback.
        try:
            operation(**arguments)
        except failure_type as failure:
            self.assertIs(failure.failure, module.FAILURES[0] if expected is None else expected)
            self.assertIs(type(failure.failure), str)
            self.assertIs(type(failure.args[0]), str)
            self.assertIn(failure.failure, module.FAILURES)
            self.assertTrue(any(failure.failure is name for name in module.FAILURES))
            self.assertIs(failure.args[0], failure.failure)
            self.assertEqual(failure.args, (failure.failure,))
            self.assertEqual(vars(failure), {"failure": failure.failure})
            self.assertIsNot(failure.failure, payload)
            self.assertIsNone(failure.__cause__)
            self.assertIsNone(failure.__context__)
            implementation_tb = failure.__traceback__.tb_next
            self.assertIsNotNone(implementation_tb)
            self.assertEqual(
                set(implementation_tb.tb_frame.f_locals),
                {"trusted", "failure", "operation", "parameters"},
            )
            rendered = "".join(
                traceback.TracebackException(
                    type(failure),
                    failure,
                    implementation_tb,
                    capture_locals=True,
                ).format()
            )
            self.assertNotIn(marker, rendered)
            self.assert_no_reachable_marker(failure, implementation_tb, marker, payload)
        else:
            self.fail("public operation did not raise its named failure")

    def check_payloads(self, inside_handler):
        for module, failure_type, derive, processor_version in UNITS:
            for payload_kind in ("dict", "text", "subclass"):
                # Build a fresh string to test object identity as well as text.
                marker = MARKER_TEXT.encode().decode()
                if payload_kind == "dict":
                    payload = {"synthetic": marker}
                elif payload_kind == "text":
                    payload = marker
                else:
                    payload = NamedFailure(module.FAILURES[0])
                    cast(Any, payload).marker = marker
                for input_name in ("window-evidence", "evidence", "policies"):
                    for stage in ("iter", "next"):
                        with self.subTest(
                            unit=module.__name__,
                            payload=payload_kind,
                            input=input_name,
                            stage=stage,
                        ):
                            operation, arguments = boundary_call(
                                module,
                                derive,
                                processor_version,
                                input_name,
                                RaisingIterable(failure_type, payload, stage),
                            )
                            if inside_handler:
                                try:
                                    raise ValueError(marker)
                                except ValueError:
                                    self.assert_safe_failure(
                                        module,
                                        failure_type,
                                        operation,
                                        arguments,
                                        marker,
                                        payload,
                                    )
                            else:
                                self.assert_safe_failure(
                                    module,
                                    failure_type,
                                    operation,
                                    arguments,
                                    marker,
                                    payload,
                                )

    def test_caller_failure_payloads_are_discarded(self):
        self.check_payloads(inside_handler=False)

    def test_caller_failure_payloads_inside_value_error_handler(self):
        self.check_payloads(inside_handler=True)

    def test_steps_and_weight_iterable_failures_are_input_invalid(self):
        # Even a plain valid name raised by the caller is not an internal refusal.
        for module, failure_type, derive, processor_version in (UNITS[0], UNITS[3]):
            for name in module.FAILURES:
                for input_name in ("window-evidence", "evidence", "policies"):
                    for stage in ("iter", "next"):
                        with self.subTest(
                            unit=module.__name__, name=name, input=input_name, stage=stage
                        ):
                            operation, arguments = boundary_call(
                                module,
                                derive,
                                processor_version,
                                input_name,
                                RaisingIterable(failure_type, name.encode().decode(), stage),
                            )
                            with self.assertRaises(failure_type) as caught:
                                operation(**arguments)
                            self.assertIs(caught.exception.failure, module.FAILURES[0])

    def check_raised(self, exception_factory):
        for module, failure_type, derive, version in UNITS:
            for input_name in ("window-evidence", "evidence", "policies", "positions"):
                for stage in ("iter", "next"):
                    for inside_handler in (False, True):
                        with self.subTest(
                            unit=module.__name__,
                            input=input_name,
                            stage=stage,
                            handler=inside_handler,
                        ):
                            # Weight intentionally requires positions to be a tuple;
                            # the hostile iterable must be refused without entering it.
                            def factory(payload, failure_type=failure_type, module=module):
                                return exception_factory(module, failure_type)

                            operation, arguments = boundary_call(
                                module,
                                derive,
                                version,
                                input_name,
                                RaisingIterable(factory, MARKER_TEXT, stage),
                            )
                            if inside_handler:
                                try:
                                    raise ValueError(MARKER_TEXT)
                                except ValueError:
                                    self.assert_safe_failure(
                                        module,
                                        failure_type,
                                        operation,
                                        arguments,
                                        MARKER_TEXT,
                                        MARKER_TEXT,
                                    )
                            else:
                                self.assert_safe_failure(
                                    module,
                                    failure_type,
                                    operation,
                                    arguments,
                                    MARKER_TEXT,
                                    MARKER_TEXT,
                                )

    def test_forged_public_and_private_names_are_input_invalid(self):
        for index in range(5):
            for private in (False, True):

                def forged(module, public, index=index, private=private):
                    signal = getattr(module, "_Refusal", public) if private else public
                    return signal(module.FAILURES[min(index, len(module.FAILURES) - 1)])

                self.check_raised(forged)

    def test_poisoned_exception_subclasses_are_never_inspected(self):
        for private in (False, True):
            for attribute in ("args", "failure", "__str__"):

                def poison(module, public, attribute=attribute, private=private):
                    base = getattr(module, "_Refusal", public) if private else public

                    def explode(*args):
                        raise ValueError(MARKER_TEXT)

                    # Construct before poisoning: the public constructor assigns failure.
                    subtype = type("PoisonedFailure", (base,), {})
                    value = subtype(MARKER_TEXT)
                    setattr(
                        subtype, attribute, explode if attribute == "__str__" else property(explode)
                    )
                    return value

                self.check_raised(poison)

    def test_non_control_base_exceptions_and_groups_are_input_invalid(self):
        class CallerFailure(BaseException):
            pass

        factories = (
            lambda module, public: CallerFailure(MARKER_TEXT),
            lambda module, public: BaseExceptionGroup(MARKER_TEXT, [CallerFailure(MARKER_TEXT)]),
            lambda module, public: ExceptionGroup(MARKER_TEXT, [ValueError(MARKER_TEXT)]),
            lambda module, public: BaseExceptionGroup(
                MARKER_TEXT, [KeyboardInterrupt(MARKER_TEXT)]
            ),
        )
        for factory in factories:
            self.check_raised(factory)

    def test_process_control_propagates(self):
        for control in (KeyboardInterrupt, SystemExit, GeneratorExit):
            for subtype in (control, type("CallerControl", (control,), {})):
                for module, _public, derive, version in UNITS:
                    for input_name in ("window-evidence", "evidence", "policies", "positions"):
                        if module is derive_weight_series and input_name == "positions":
                            continue  # Its tuple-only API rejects this before iteration.
                        for stage in ("iter", "next"):
                            for inside_handler in (False, True):
                                operation, arguments = boundary_call(
                                    module,
                                    derive,
                                    version,
                                    input_name,
                                    RaisingIterable(subtype, MARKER_TEXT, stage),
                                )

                                def check(
                                    arguments=arguments, operation=operation, subtype=subtype
                                ):
                                    try:
                                        operation(**arguments)
                                    except BaseException as failure:
                                        self.assertIs(type(failure), subtype)
                                    else:
                                        self.fail("process control was swallowed")

                                if inside_handler:
                                    try:
                                        raise ValueError(MARKER_TEXT)
                                    except ValueError:
                                        check()
                                else:
                                    check()

    def test_nested_values_are_refused_before_caller_hooks_run(self):
        class CallerFailure(BaseException):
            pass

        for hook in ("__eq__", "__hash__", "__len__", "__bool__", "__lt__"):
            for raised in (ValueError, CallerFailure):
                calls = []

                def explode(*args, calls=calls, hook=hook, raised=raised):
                    calls.append(hook)
                    raise raised(MARKER_TEXT)

                hostile_type = type("HostileText", (str,), {hook: explode})
                hostile = hostile_type(MARKER_TEXT)
                for module, public, _derive, _version in UNITS:
                    operation, base = valid_inputs(module)
                    item, policy, position = (
                        base["evidence"][0],
                        base["policies"][0],
                        base["positions"][0],
                    )
                    mutations: list[tuple[str, Any]] = [
                        ("evidence", (replace(item, **{field: hostile}),))
                        for field in (
                            "source_system_kind",
                            "origin",
                            "selection_kind",
                            "record_id",
                            "job_failed",
                        )
                    ]
                    mutations += (
                        [
                            (
                                "evidence",
                                (
                                    replace(
                                        item,
                                        last_revision=replace(item.last_revision, kind=hostile),
                                    ),
                                ),
                            )
                        ]
                        if module is not derive_daily_steps
                        else [
                            (
                                "evidence",
                                (replace(item, outcome=replace(item.outcome, kind=hostile)),),
                            )
                        ]
                    )
                    mutations += [
                        ("policies", (replace(policy, origins=((hostile, "origin"),)),)),
                        ("policies", (replace(policy, policy_id=hostile),)),
                        ("policies", (replace(policy, first_date=hostile),)),
                        ("positions", (replace(position, installation_id=hostile),)),
                        ("processor_version", hostile),
                    ]
                    for name, value in mutations:
                        for inside_handler in (False, True):
                            with self.subTest(
                                unit=module.__name__,
                                hook=hook,
                                raised=raised.__name__,
                                input=name,
                                handler=inside_handler,
                            ):
                                arguments = dict(base, **{name: value})

                                def check(
                                    arguments=arguments,
                                    base=base,
                                    hostile=hostile,
                                    module=module,
                                    name=name,
                                    operation=operation,
                                    public=public,
                                    value=value,
                                ):
                                    self.assert_safe_failure(
                                        module, public, operation, arguments, MARKER_TEXT, hostile
                                    )
                                    if name == "evidence":
                                        self.assert_safe_failure(
                                            module,
                                            public,
                                            module.evidence_window,
                                            {"local_date": base["local_date"], "evidence": value},
                                            MARKER_TEXT,
                                            hostile,
                                        )

                                if inside_handler:
                                    try:
                                        raise ValueError(MARKER_TEXT)
                                    except ValueError:
                                        check()
                                else:
                                    check()
                                self.assertEqual(calls, [])

    def test_internal_named_refusals_keep_their_module_constants(self):
        for module, public, _derive, _version in UNITS:
            operation, base = valid_inputs(module)
            # Establish that these synthetic facts yield a measured result.
            self.assertEqual(operation(**base).header.primary_state, "measured")
            cases = (
                (module.FAILURES[0], dict(base, local_date=MARKER_TEXT)),
                (module.FAILURES[1], dict(base, processor_version="synthetic-unsupported")),
                (
                    module.FAILURES[2],
                    dict(base, evidence=(replace(base["evidence"][0], outcome=None),)),
                ),
            )
            for expected, arguments in cases:
                for inside_handler in (False, True):
                    if inside_handler:
                        try:
                            raise ValueError(MARKER_TEXT)
                        except ValueError:
                            self.assert_safe_failure(
                                module,
                                public,
                                operation,
                                arguments,
                                MARKER_TEXT,
                                MARKER_TEXT,
                                expected,
                            )
                    else:
                        self.assert_safe_failure(
                            module, public, operation, arguments, MARKER_TEXT, MARKER_TEXT, expected
                        )
            real = summary_contract.build_summary
            for inside_handler in (False, True):
                calls = []

                def refuse_final(*, calls=calls, real=real, **kwargs):
                    calls.append(1)
                    if len(calls) == 2:
                        raise summary_contract.SummaryContractFailure(MARKER_TEXT)
                    return real(**kwargs)

                with mock.patch.object(summary_contract, "build_summary", refuse_final):
                    if inside_handler:
                        try:
                            raise ValueError(MARKER_TEXT)
                        except ValueError:
                            self.assert_safe_failure(
                                module,
                                public,
                                operation,
                                base,
                                MARKER_TEXT,
                                MARKER_TEXT,
                                module.FAILURES[3],
                            )
                    else:
                        self.assert_safe_failure(
                            module,
                            public,
                            operation,
                            base,
                            MARKER_TEXT,
                            MARKER_TEXT,
                            module.FAILURES[3],
                        )
                self.assertEqual(len(calls), 2)
        module = derive_daily_steps
        operation, arguments = valid_inputs(module, count=2**53 - 1)
        _, second = valid_inputs(module, record_id=2, count=2**53 - 1, hour=9)
        arguments["evidence"] += second["evidence"]
        with mock.patch.object(module.interpret_steps, "COUNT_MAX", 2**53 - 1):
            for inside_handler in (False, True):
                if inside_handler:
                    try:
                        raise ValueError(MARKER_TEXT)
                    except ValueError:
                        self.assert_safe_failure(
                            module,
                            module.DailyStepsFailure,
                            operation,
                            arguments,
                            MARKER_TEXT,
                            MARKER_TEXT,
                            module.FAILURES[4],
                        )
                else:
                    self.assert_safe_failure(
                        module,
                        module.DailyStepsFailure,
                        operation,
                        arguments,
                        MARKER_TEXT,
                        MARKER_TEXT,
                        module.FAILURES[4],
                    )

    def test_active_throw_and_exit_contexts_are_discarded(self):
        for module, public, derive, version in UNITS:
            for input_name in ("window-evidence", "evidence", "policies"):
                operation, arguments = boundary_call(
                    module,
                    derive,
                    version,
                    input_name,
                    RaisingIterable(module._Refusal, module.FAILURES[2], "next"),
                )

                def suspended(
                    arguments=arguments, module=module, operation=operation, public=public
                ):
                    try:
                        yield
                    except ValueError:
                        self.assert_safe_failure(
                            module, public, operation, arguments, MARKER_TEXT, MARKER_TEXT
                        )

                generator = suspended()
                next(generator)
                with self.assertRaises(StopIteration):
                    generator.throw(ValueError(MARKER_TEXT))
                test = self

                class ExitCheck:
                    def __enter__(self):
                        return self

                    def __exit__(
                        self,
                        *exception,
                        arguments=arguments,
                        module=module,
                        operation=operation,
                        public=public,
                        test=test,
                    ):
                        test.assert_safe_failure(
                            module, public, operation, arguments, MARKER_TEXT, MARKER_TEXT
                        )
                        return True

                with ExitCheck():
                    raise ValueError(MARKER_TEXT)

    def test_record_subclasses_are_refused_without_running_hooks(self):
        calls = []
        for module, public, _derive, _version in UNITS:
            operation, arguments = valid_inputs(module)
            item = arguments["evidence"][0]

            class CallerRecord(type(item)):
                def __getattribute__(self, name):
                    calls.append(name)
                    raise ValueError(MARKER_TEXT)

            subclass = object.__new__(CallerRecord)
            self.assert_safe_failure(
                module,
                public,
                operation,
                dict(arguments, evidence=(subclass,)),
                MARKER_TEXT,
                subclass,
            )
            self.assertEqual(calls, [])

    def test_watermarks_match_published_builder_and_utc_equivalents(self):
        class RepeatedHour(tzinfo):
            # Equivalent to summary-contract@1's synthetic repeated-hour zone.
            def utcoffset(self, value):
                wall = value.replace(tzinfo=None, fold=0)
                if wall < datetime(2026, 11, 1, 1):
                    return timedelta(hours=-4)
                if wall >= datetime(2026, 11, 1, 2):
                    return timedelta(hours=-5)
                return timedelta(hours=-5 if value.fold else -4)

        class CustomOffset(tzinfo):
            def utcoffset(self, value):
                return timedelta(hours=5, minutes=45, seconds=12, microseconds=345)

        cases = []
        for zone in (
            RepeatedHour(),  # ty: ignore[abstract-class-instantiation] - Only utcoffset is used; tzinfo permits omitted hooks at runtime.
            CustomOffset(),  # ty: ignore[abstract-class-instantiation] - Only utcoffset is used; tzinfo permits omitted hooks at runtime.
            timezone(timedelta(hours=-3, minutes=-30)),
            ZoneInfo("America/New_York"),
            UTC,
        ):
            cases.append(
                (
                    datetime(2026, 11, 1, 1, 45, tzinfo=zone),
                    datetime(2026, 11, 1, 1, 15, fold=1, tzinfo=zone)
                    if isinstance(zone, (RepeatedHour, ZoneInfo))
                    else datetime(2026, 11, 1, 2, 15, tzinfo=zone),
                )
            )
        # UTC normalization may reach, but must not overflow, either calendar end.
        cases.extend(
            (moment, moment)
            for moment in (
                datetime(1, 1, 1, tzinfo=UTC),
                datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=UTC),
            )
        )
        for module, _public, _derive, version in UNITS:
            operation, base = valid_inputs(module)
            for receipt, processed in cases:
                with self.subTest(
                    unit=module.__name__, zone=type(receipt.tzinfo).__name__, year=receipt.year
                ):
                    positions = (
                        summary_contract.DeliveryPosition("synthetic", 1, receipt, processed),
                    )
                    normalized = (
                        replace(
                            positions[0],
                            receipt_time=receipt.astimezone(UTC),
                            processed_at=processed.astimezone(UTC),
                        ),
                    )
                    # Match all canonical bytes and digest with measured evidence.
                    self.assertEqual(
                        operation(**dict(base, positions=positions)),
                        operation(**dict(base, positions=normalized)),
                    )
                    # Independently exercise the published builder on the original
                    # caller timestamps, including its UTC/fold validation.
                    expected = summary_contract.build_summary(
                        measure=module.MEASURE,
                        record_type=module.RECORD_TYPE,
                        local_date=base["local_date"],
                        derivation_version=module.DERIVATION_VERSION,
                        processor_version=version,
                        source_selection_policy=None,
                        evidence=(),
                        reported_conditions=(),
                        positions=positions,
                        body=None,
                    )
                    self.assertEqual(
                        operation(**dict(base, evidence=(), policies=(), positions=positions)),
                        expected,
                    )

    def test_timezone_hooks_finish_before_trusted_builds(self):
        for module, _public, _derive, _version in UNITS:
            calls = []

            class CallerTimezone(tzinfo):
                def utcoffset(self, value, calls=calls, module=module):
                    calls.append(value.fold)
                    # Match the two calls the published contract makes per timestamp.
                    if len(calls) > 4:
                        raise module._Refusal(MARKER_TEXT)
                    return timedelta(hours=5, minutes=30)

                def dst(self, value):
                    raise BaseException(MARKER_TEXT)

                def tzname(self, value):
                    raise BaseException(MARKER_TEXT)

                def fromutc(self, value):
                    raise BaseException(MARKER_TEXT)

            operation, base = valid_inputs(module)
            moment = datetime(2026, 1, 15, tzinfo=CallerTimezone())
            positions = (replace(base["positions"][0], receipt_time=moment, processed_at=moment),)
            real = summary_contract.build_summary
            builds = []

            def check_trusted(*, builds=builds, calls=calls, real=real, **kwargs):
                builds.append(1)
                self.assertEqual(len(calls), 4)
                for position in kwargs["positions"]:
                    self.assertIs(position.receipt_time.tzinfo, UTC)
                    self.assertIs(position.processed_at.tzinfo, UTC)
                return real(**kwargs)

            with mock.patch.object(summary_contract, "build_summary", check_trusted):
                self.assertEqual(
                    operation(**dict(base, positions=positions)).header.primary_state, "measured"
                )
            self.assertEqual(len(builds), 2)
            self.assertEqual(len(calls), 4)

    def test_hostile_timezone_callbacks_are_input_invalid_without_leaking(self):
        class CallerFailure(BaseException):
            pass

        for module, public, _derive, _version in UNITS:
            operation, base = valid_inputs(module)
            for hook in ("utcoffset", "dst", "tzname", "fromutc"):
                for bad in (
                    ValueError(MARKER_TEXT),
                    CallerFailure(MARKER_TEXT),
                    module._Refusal(module.FAILURES[2]),
                    public(module.FAILURES[2]),
                    object(),
                    None,
                    timedelta(days=1),
                    -timedelta(days=1),
                ):

                    def invoke(*args, bad=bad):
                        if isinstance(bad, BaseException):
                            raise bad
                        return bad

                    # Conversion to UTC normally calls only utcoffset. Delegate
                    # from it to each other caller hook to cover failures there;
                    # unused hooks are allowed (and never run), as tested above.
                    methods = {hook: invoke}
                    if hook != "utcoffset":
                        methods["utcoffset"] = lambda self, value, hook=hook: getattr(self, hook)(
                            value
                        )
                    zone = type("HostileTimezone", (tzinfo,), methods)()
                    for field in ("receipt_time", "processed_at"):
                        with self.subTest(
                            unit=module.__name__, hook=hook, bad=type(bad).__name__, field=field
                        ):
                            positions = (
                                replace(
                                    base["positions"][0],
                                    **{field: datetime(2026, 1, 15, tzinfo=zone)},
                                ),
                            )
                            self.assert_safe_failure(
                                module,
                                public,
                                operation,
                                dict(base, positions=positions),
                                MARKER_TEXT,
                                zone,
                            )
            for moment in (
                datetime(2026, 1, 15),
                datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=1))),
                datetime(9999, 12, 31, 23, tzinfo=timezone(timedelta(hours=-1))),
            ):
                positions = (
                    replace(base["positions"][0], receipt_time=moment, processed_at=moment),
                )
                self.assert_safe_failure(
                    module, public, operation, dict(base, positions=positions), MARKER_TEXT, moment
                )

    def test_weight_unsupported_precedes_malformed_evidence_and_traversal(self):
        module, public, operation, version = UNITS[3]
        _, base = valid_inputs(module)
        item = base["evidence"][0]
        evidence_cases = [(object(),)]
        evidence_cases.extend(
            (replace(item, **{field: object()}),)
            for field in (
                "record_id",
                "source_system_kind",
                "origin",
                "selection_id",
                "selection_kind",
                "outcome",
                "job_failed",
                "last_revision",
            )
        )
        evidence_cases.append(RaisingIterable(module._Refusal, module.FAILURES[2], "iter"))
        for evidence in evidence_cases:
            with self.subTest(evidence=type(evidence).__name__):
                self.assert_safe_failure(
                    module,
                    public,
                    operation,
                    dict(base, processor_version="interpret-weight@2", evidence=evidence),
                    MARKER_TEXT,
                    evidence,
                    module.FAILURES[1],
                )

    def test_pinned_processor_order_with_evidence_under_unsupported_version(self):
        # Steps/Heart Rate pin unsupported when all evidence versions match it;
        # Sleep also pins unsupported before reading evidence or waiting for it.
        for module, public, operation, version in UNITS[:3]:
            _, base = valid_inputs(module)
            item = base["evidence"][0]
            unsupported = version.rsplit("@", 1)[0] + "@2"
            item = replace(
                item,
                last_revision=replace(item.last_revision, processor_version=unsupported),
                outcome=replace(item.outcome, processor_version=unsupported),
            )
            self.assert_safe_failure(
                module,
                public,
                operation,
                dict(base, processor_version=unsupported, evidence=(item,)),
                MARKER_TEXT,
                item,
                module.FAILURES[1],
            )
            self.assert_safe_failure(
                module,
                public,
                operation,
                dict(base, processor_version=unsupported, evidence=(replace(item, outcome=None),)),
                MARKER_TEXT,
                item,
                module.FAILURES[1],
            )

    def test_steps_and_sleep_input_faults_precede_pending(self):
        # Heart Rate explicitly leaves multiple-fault precedence open.
        for module, public, operation, _version in (UNITS[0], UNITS[2]):
            _, base = valid_inputs(module)
            pending = replace(base["evidence"][0], outcome=None)
            _, second = valid_inputs(module, record_id=2, hour=9)
            for changes in (
                {"positions": ()},
                {"evidence": (pending, replace(second["evidence"][0], origin=object()))},
                {"evidence": (pending, pending)},
                {"policies": base["policies"] + (replace(base["policies"][0], policy_id=2),)},
            ):
                arguments = dict(base, evidence=(pending,))
                arguments.update(cast(dict[str, Any], changes))
                self.assert_safe_failure(module, public, operation, arguments, MARKER_TEXT, pending)
            self.assertIsInstance(
                module.evidence_window(local_date=base["local_date"], evidence=(pending,)), tuple
            )


if __name__ == "__main__":
    unittest.main()
