"""Synthetic regressions for numeric domains in supplied Sleep revisions."""

import hashlib
import json
import unittest
from dataclasses import replace
from datetime import UTC, date, datetime

from activity_tracker_portal import derive_sleep_summary as sleep
from activity_tracker_portal import summary_contract
from activity_tracker_portal.interpret_sleep_session import PROCESSOR
from activity_tracker_portal.interpret_source_projection import (
    CanonicalRevision,
    ProcessingInput,
    interpret,
)

DAY = date(2026, 1, 16)
VERSION = "interpret-sleep-session@1"
INVALID = "sleep-summary-input-invalid"
ORIGIN = "org.synthetic.sleep.revision-types"
SLOTS = ("current", "placing-last", "nonplacing-last")
OPERATIONS = ("derive", "window")
INSTANT = datetime(2026, 1, 20, tzinfo=UTC)
POSITIONS = (summary_contract.DeliveryPosition("synthetic-sender", 1, INSTANT, INSTANT),)


def encoded(value):
    # Fixtures contain only ASCII strings and integral JSON numbers.
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def revision(day, selection_id, outcome_id):
    start = f"2026-01-{day:02d}T00:00:00Z"
    end = f"2026-01-{day:02d}T08:00:00Z"
    data = encoded(
        {
            "record_type": "sleep-session",
            "projection_schema_version": 1,
            "projection_implementation_version": "0.1.0-synthetic",
            "sdk_version": "androidx.health.connect:connect-client:1.1.0",
            "provider_version": "synthetic-provider-1",
            "metadata": {
                "id": "synthetic-sleep-revision-types",
                "data_origin": {"package_name": ORIGIN},
                "last_modified_time": "2026-01-20T00:00:00Z",
                "recording_method": 2,
                "client_record_id": "synthetic-client",
                "client_record_version": "1",
            },
            "record": {
                "start_time": start,
                "end_time": end,
                "start_zone_offset": "+00:00",
                "end_zone_offset": "+00:00",
                "stages": [{"start_time": start, "end_time": end, "stage": 2}],
            },
        }
    )
    result = interpret(
        ProcessingInput(
            "health-connect",
            ORIGIN,
            "sleep-session",
            "synthetic-sleep-revision-types",
            1,
            selection_id,
            selection_id + 7,
            hashlib.sha256(data).hexdigest(),
            INSTANT,
            1,
            data,
        ),
        PROCESSOR,  # ty: ignore[invalid-argument-type]  # Frozen processor attributes satisfy the protocol read-only use at runtime.
        (),
    )
    if not isinstance(result, CanonicalRevision):
        raise AssertionError(f"fixture is not a CanonicalRevision: {result!r}")
    return sleep.SleepOutcome(
        outcome_id,
        "revision",
        result.processor_version,
        result.policy_identity,
        result.header_bytes,
        result.body_bytes,
    )


class SleepRevisionNumericTypesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.current = revision(16, 101, 201)
        cls.previous = revision(13, 100, 200)

    def item_with_revision(self, slot, field, value):
        original = self.current if slot != "nonplacing-last" else self.previous
        header = json.loads(original.header_bytes)
        changes = {}
        if field == "body_version":
            header["body_schema"]["body_version"] = value
        else:
            body = json.loads(original.body_bytes)
            body["stages"][0]["stage"] = value
            changes["body_bytes"] = encoded(body)
            # Keep the digest valid so the stage domain is the only defect.
            header["body_sha256"] = hashlib.sha256(changes["body_bytes"]).hexdigest()
        replacement = replace(original, header_bytes=encoded(header), **changes)
        item = sleep.SleepEvidence(
            1, "health-connect", ORIGIN, 101, "projection", self.current, False, self.previous
        )
        if slot == "current":
            return replace(item, outcome=replacement)
        if slot == "placing-last":
            return replace(item, outcome=None, job_failed=True, last_revision=replacement)
        return replace(item, last_revision=replacement)

    def call(self, operation, item):
        arguments = {"local_date": DAY, "evidence": (item,)}
        if operation == "window":
            return sleep.evidence_window(**arguments)
        return sleep.derive_sleep_summary(
            **arguments, processor_version=VERSION, policies=(), positions=POSITIONS
        )

    def assert_refused(self, operation, item):
        with self.assertRaises(sleep.SleepSummaryFailure) as caught:
            self.call(operation, item)
        self.assertEqual(caught.exception.failure, INVALID)
        self.assertEqual(caught.exception.args, (INVALID,))

    def test_non_numeric_or_unsupported_body_versions_are_refused(self):
        for value in (True, False, 2, "1", None):
            for slot in SLOTS:
                for operation in OPERATIONS:
                    with self.subTest(
                        value=value, value_type=type(value).__name__, slot=slot, operation=operation
                    ):
                        self.assert_refused(
                            operation, self.item_with_revision(slot, "body_version", value)
                        )

    def test_numeric_body_version_one_is_accepted(self):
        for slot in SLOTS:
            for operation in OPERATIONS:
                with self.subTest(slot=slot, operation=operation):
                    result = self.call(operation, self.item_with_revision(slot, "body_version", 1))
                    if operation == "window":
                        self.assertEqual(result, (date(2026, 1, 14), date(2026, 1, 18)))
                    else:
                        self.assertEqual(
                            result.header.primary_state,
                            "failed" if slot == "placing-last" else "measured",
                        )

    def test_boolean_stage_codes_are_refused(self):
        for value in (True, False):
            for slot in SLOTS:
                for operation in OPERATIONS:
                    with self.subTest(value=value, slot=slot, operation=operation):
                        self.assert_refused(
                            operation, self.item_with_revision(slot, "stage", value)
                        )

    def test_numeric_stage_codes_remain_accepted(self):
        for value in range(8):
            for slot in SLOTS:
                for operation in OPERATIONS:
                    with self.subTest(value=value, slot=slot, operation=operation):
                        result = self.call(operation, self.item_with_revision(slot, "stage", value))
                        if operation == "derive" and slot == "current":
                            totals = json.loads(result.body_bytes)["totals"]
                            duration = str(8 * 60 * 60 * 10**9)
                            self.assertEqual(totals["stage_ns"], {str(value): duration})
                            self.assertEqual(
                                totals["asleep_ns"], duration if value in (2, 4, 5, 6) else "0"
                            )
                            self.assertEqual(
                                totals["awake_ns"], duration if value in (1, 3, 7) else "0"
                            )
                            self.assertEqual(
                                totals["unclassified_ns"], duration if value == 0 else "0"
                            )


if __name__ == "__main__":
    unittest.main()
