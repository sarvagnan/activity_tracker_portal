"""Synthetic regressions for caller-raised derive failures and traceback privacy."""

from datetime import date, datetime, timezone
import traceback
import unittest

from activity_tracker_portal import (
    derive_daily_steps,
    derive_heart_rate_summary,
    derive_sleep_summary,
    derive_weight_series,
    summary_contract,
)


MARKER_TEXT = "synthetic-derive-private-marker-7314159"
UNITS = (
    (derive_daily_steps, derive_daily_steps.DailyStepsFailure,
     derive_daily_steps.derive_daily_steps, derive_daily_steps.PROCESSOR_VERSION),
    (derive_heart_rate_summary, derive_heart_rate_summary.HeartRateSummaryFailure,
     derive_heart_rate_summary.derive_heart_rate_summary,
     sorted(derive_heart_rate_summary.PROCESSOR_VERSIONS)[0]),
    (derive_sleep_summary, derive_sleep_summary.SleepSummaryFailure,
     derive_sleep_summary.derive_sleep_summary,
     sorted(derive_sleep_summary.SUPPORTED_PROCESSOR_VERSIONS)[0]),
    (derive_weight_series, derive_weight_series.WeightSeriesFailure,
     derive_weight_series.derive_weight_series, derive_weight_series.PROCESSOR_VERSION),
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
    instant = datetime(2026, 1, 15, tzinfo=timezone.utc)
    arguments.update(
        processor_version=processor_version, policies=(),
        positions=(summary_contract.DeliveryPosition("synthetic", 1, instant, instant),),
    )
    arguments[input_name] = iterable
    return derive, arguments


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

    def assert_safe_failure(self, module, failure_type, operation, arguments, marker, payload):
        # Inspect while attached: unittest.assertRaises clears the traceback.
        try:
            operation(**arguments)
        except failure_type as failure:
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
            rendered = "".join(traceback.TracebackException(
                type(failure), failure, implementation_tb, capture_locals=True,
            ).format())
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
                    payload.marker = marker
                for input_name in ("window-evidence", "evidence", "policies"):
                    for stage in ("iter", "next"):
                        with self.subTest(unit=module.__name__, payload=payload_kind,
                                          input=input_name, stage=stage):
                            operation, arguments = boundary_call(
                                module, derive, processor_version, input_name,
                                RaisingIterable(failure_type, payload, stage),
                            )
                            if inside_handler:
                                try:
                                    raise ValueError(marker)
                                except ValueError:
                                    self.assert_safe_failure(
                                        module, failure_type, operation, arguments, marker, payload,
                                    )
                            else:
                                self.assert_safe_failure(
                                    module, failure_type, operation, arguments, marker, payload,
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
                        with self.subTest(unit=module.__name__, name=name,
                                          input=input_name, stage=stage):
                            operation, arguments = boundary_call(
                                module, derive, processor_version, input_name,
                                RaisingIterable(failure_type, name.encode().decode(), stage),
                            )
                            with self.assertRaises(failure_type) as caught:
                                operation(**arguments)
                            self.assertIs(caught.exception.failure, module.FAILURES[0])


if __name__ == "__main__":
    unittest.main()
