"""Acceptance tests for `compose-weight-range@1`.

Requirement numbers refer to `packs/compose-weight-range-1.spec.md`. Every input is synthetic. Valued and unvalued
days are real weight-series Health Summaries: synthetic Weight projections are turned into Canonical Revisions by the
published `interpret_source_projection.interpret` with `interpret_weight.PROCESSOR`, and each day is derived by the
published `derive_weight_series.derive_weight_series`, as derive-weight-series@1's own suite builds them. Days of other
derivation versions, extreme values, and damaged bodies are built by the published `summary_contract.build_summary`
with bodies this file encodes, or by `dataclasses.replace` of real summaries. Expected entries come from a short model
of R8-R10 in this file, which works from each fixture day's own facts (its date, its weighings, and the state,
conditions, and latest point they give), never from the decoder or the unit. Marker dates, instants, masses,
identities, versions, and text prove that failures, tracebacks, and representations carry no input.
"""

from __future__ import annotations

import ast
import collections
import collections.abc
import contextlib
import dataclasses
import functools
import hashlib
import importlib.util
import inspect
import itertools
import json
import os
import random
import re
import struct
import subprocess
import sys
import traceback
import types
import unittest
import weakref
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

from activity_tracker_portal import compose_weight_range as unit
from activity_tracker_portal import derive_weight_series, range_summary_contract, summary_contract
from activity_tracker_portal.compose_weight_range import (
    COMPOSITION_VERSION,
    FAILURES,
    MEASURE,
    RECORD_TYPE,
    SUPPORTED_DERIVATION_VERSIONS,
    WeightDay,
    WeightRange,
    WeightRangeFailure,
    compose_weight_range,
)
from activity_tracker_portal.derive_weight_series import (
    RevisionBytes,
    WeightEvidence,
    WeightOutcome,
    WeightPoint,
    WeightSeriesBody,
    WeightSeriesFailure,
    WeightTie,
    decode_weight_series_body,
)
from activity_tracker_portal.interpret_source_projection import (
    CanonicalRevision,
    ProcessingInput,
    interpret,
)
from activity_tracker_portal.interpret_weight import PROCESSOR
from activity_tracker_portal.range_summary_contract import (
    RangeDay,
    RangePeriod,
    RangeSummary,
    RangeSummaryFailure,
    calendar_month_period,
    calendar_year_period,
    custom_period,
    iso_week_period,
    last_year_period,
    preset_period,
    summarize_range,
)
from activity_tracker_portal.summary_contract import (
    Coverage,
    DataWatermark,
    DeliveryPosition,
    EvidenceEntry,
    HealthSummary,
    SummaryContractFailure,
    SummaryHeader,
    build_summary,
    decode_summary,
)

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
CONTRACT = json.loads(
    (ROOT / "governance/scopes/compose-weight-range.1.json").read_text(encoding="utf-8")
)
EFFECTS = json.loads(
    (ROOT / "packs/compose-weight-range-1.effects.json").read_text(encoding="utf-8")
)
SCOPE_MAP = (ROOT / "docs/governance/scope-map.md").read_text(encoding="utf-8")
MODULE_SOURCE = Path(unit.__file__).read_text(encoding="utf-8")

COMPOSITION = "compose-weight-range@1"
INVALID = "weight-range-input-invalid"
UNSUPPORTED = "weight-range-derivation-unsupported"
INVARIANT = "weight-range-invariant-violated"
V1 = "derive-weight-series@1"
V2 = "derive-weight-series@2"
PV = "interpret-weight@1"
HC = "health-connect"
ORIGIN_A = "org.synthetic.scale"
D = date(2026, 1, 15)
WEEK = RangePeriod("iso-week", date(2026, 1, 12), date(2026, 1, 18))
LMT_TEXT = "2026-01-15T09:00:00Z"
LMT = datetime(2026, 1, 15, 9, tzinfo=UTC)
POSITIONS = (
    DeliveryPosition(
        "installation-a",
        41,
        datetime(2026, 1, 17, 22, tzinfo=UTC),
        datetime(2026, 1, 17, 22, 0, 3, tzinfo=UTC),
    ),
)
SLOT = '"@@mass@@"'

# The spec's vocabularies, written out independently of every module.
STATE_NAMES = (
    "measured",
    "partial",
    "missing",
    "failed",
    "quarantined",
    "policy-pending",
    "unresolved",
)
VALUED = ("measured", "partial")
UNVALUED = ("missing", "failed", "quarantined", "policy-pending", "unresolved")
EVIDENCE_NAMES = (
    "classification-conflict",
    "duplicate-grouped",
    "equal-time-conflict",
    "inferred-attribution",
    "selection-unresolved",
    "source-conflict",
    "unallocatable-interval",
)
PUBLICATION_NAMES = (
    "conflicted",
    "newer-evidence-pending",
    "reconciliation-failed",
    "reconciliation-pending",
    "refresh-failed",
    "superseded",
)
STANDING_NAMES = (
    "contributing",
    "unresolved",
    "in-conflict",
    "policy-pending",
    "failed",
    "quarantined",
)
CONTROL = (KeyboardInterrupt, SystemExit, GeneratorExit)

# Markers: no failure, traceback, or repr may show them.
MARKER_TEXT = "synthetic-compose-marker-7314159"
MARKER_DAY = date(2031, 7, 29)
MARKER_INSTANT = "2031-07-29T07:15:31.415926535Z"
MARKER_LATER = "2031-07-29T07:15:32.415926535Z"
MARKER_GRAMS = "73141.59265"
MARKER_OTHER_GRAMS = "73141.59266"
MARKER_RECORD = 8_314_159_265
MARKER_INSTALLATION = "installation-marker-27182"
MARKER_DERIVATION = "derive-weight-series@7314159"
MARKER_PERIOD = RangePeriod("custom", date(2031, 7, 27), date(2031, 8, 2))
MARKER_POSITIONS = (
    DeliveryPosition(
        MARKER_INSTALLATION,
        7_182_818,
        datetime(2031, 7, 30, 1, tzinfo=UTC),
        datetime(2031, 7, 30, 1, 0, 2, tzinfo=UTC),
    ),
)


# ---- Time and number oracles ----

INSTANT_TEXT = re.compile(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d{3}|\d{6}|\d{9}))?Z")
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def some[T](value: T | None) -> T:
    """A value an earlier step guarantees is present; a missing one fails the test that relies on it."""
    if value is None:
        raise AssertionError("expected a value, found None")
    return value


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def epoch_ns(text: str) -> int:
    year, month, day, hour, minute, second, fraction = some(INSTANT_TEXT.fullmatch(text)).groups()
    whole = datetime(
        int(year), int(month), int(day), int(hour), int(minute), int(second), tzinfo=UTC
    )
    return (whole - EPOCH) // timedelta(seconds=1) * 10**9 + int((fraction or "").ljust(9, "0"))


def text9(ns: int) -> str:
    """The body's instant form: UTC, nine fraction digits, fixed width."""
    seconds, fraction = divmod(ns, 10**9)
    moment = datetime(1970, 1, 1) + timedelta(seconds=seconds)
    return (
        f"{moment.year:04d}-{moment.month:02d}-{moment.day:02d}T{moment.hour:02d}:{moment.minute:02d}:"
        f"{moment.second:02d}.{fraction:09d}Z"
    )


def offset_seconds(offset: str) -> int:
    sign = -1 if offset[0] == "-" else 1
    return sign * (int(offset[1:3]) * 3600 + int(offset[4:6]) * 60)


def local_date_of(text: str, offset: str) -> date:
    year, month, day, hour, minute, second, _ = some(INSTANT_TEXT.fullmatch(text)).groups()
    moment = datetime(int(year), int(month), int(day), int(hour), int(minute), int(second))
    return (moment + timedelta(seconds=offset_seconds(offset))).date()


def es_number(value) -> str:
    """ECMAScript Number::toString (RFC 8785) of a binary64 value."""
    value = float(value)
    if value == 0:
        return "0"
    if value < 0:
        return "-" + es_number(-value)
    _, digit_tuple, raw_exponent = Decimal(repr(value)).as_tuple()
    exponent = cast(int, raw_exponent)  # a finite value always has an integer exponent
    digits = "".join(map(str, digit_tuple))
    stripped = digits.rstrip("0") or "0"
    exponent += len(digits) - len(stripped)
    k = len(stripped)
    n = k + exponent
    if k <= n <= 21:
        return stripped + "0" * (n - k)
    if 0 < n <= 21:
        return stripped[:n] + "." + stripped[n:]
    if -6 < n <= 0:
        return "0." + "0" * (-n) + stripped
    mantissa = stripped if k == 1 else stripped[0] + "." + stripped[1:]
    return f"{mantissa}e{'+' if n - 1 >= 0 else '-'}{abs(n - 1)}"


def canonical(value: Any) -> str:
    """This suite's own RFC 8785 writer, for the values bodies hold."""
    if value is None:
        return "null"
    if type(value) is int:
        return str(value)
    if type(value) is float:
        return es_number(value)
    if type(value) is str:
        return json.dumps(value, ensure_ascii=False)
    if type(value) in (list, tuple):
        return "[" + ",".join(canonical(item) for item in value) + "]"
    if type(value) is dict:
        keys = sorted(value, key=lambda key: cast(str, key).encode("utf-16-be"))
        return "{" + ",".join(canonical(key) + ":" + canonical(value[key]) for key in keys) + "}"
    raise TypeError(type(value))


def encoded(value) -> bytes:
    return canonical(value).encode("utf-8")


def bits(value: float) -> bytes:
    return struct.pack(">d", value)


# ---- Synthetic Weight records, revisions, and derived days ----


@functools.cache
def revision(
    record_id: int, selection_id: int, origin: str, instant: str, offset: str, grams: str
) -> tuple[bytes, bytes, str]:
    """Canonical Revision header bytes, body bytes, and policy identity, from the published processor."""
    identity = f"synthetic-source-{record_id}"
    record = {"time": instant, "zone_offset": offset, "weight_grams": SLOT[1:-1]}
    projection = {
        "record_type": "weight",
        "projection_schema_version": 1,
        "projection_implementation_version": "0.1.0-synthetic",
        "sdk_version": "androidx.health.connect:connect-client:1.1.0",
        "provider_version": "synthetic-provider-1",
        "metadata": {
            "id": identity,
            "data_origin": {"package_name": origin},
            "last_modified_time": LMT_TEXT,
            "client_record_version": "0",
            "recording_method": 0,
        },
        "record": record,
    }
    text = json.dumps(projection, ensure_ascii=False, separators=(",", ":"))
    data = text.replace(SLOT, grams).encode("utf-8")
    result = interpret(
        ProcessingInput(
            HC,
            origin,
            "weight",
            identity,
            record_id,
            selection_id,
            record_id + 7,
            sha(data),
            LMT,
            1,
            data,
        ),
        PROCESSOR,  # ty: ignore[invalid-argument-type]  # Frozen processor attributes satisfy the protocol read-only use at runtime.
        [],
    )
    assert type(result) is CanonicalRevision, result
    return result.header_bytes, result.body_bytes, result.policy_identity


@dataclasses.dataclass(frozen=True)
class Weighing:
    """A synthetic Weight record. Status: usable, quarantine, policy-pending, unmodeled, failed, or conflict."""

    record_id: int
    instant: str
    grams: str = "72500.5"
    status: str = "usable"
    offset: str = "+00:00"
    origin: str = ORIGIN_A

    @property
    def ns(self) -> int:
        return epoch_ns(self.instant)

    @property
    def mass(self) -> float:
        return float(json.loads(self.grams))

    @property
    def local_date(self) -> date:
        return local_date_of(self.instant, self.offset)


OUTCOME_KIND = {
    "quarantine": "quarantine",
    "policy-pending": "policy-pending",
    "unmodeled": "unmodeled",
}


def evidence_of(weighing: Weighing) -> WeightEvidence:
    """The record as operational-store@6's summary-evidence read lists it, as derive-weight-series@1's suite does."""
    last = weighing.record_id * 100 + 3
    current = last + 1 if weighing.status in ("failed", "conflict") else last
    header, body, identity = revision(
        weighing.record_id, last, weighing.origin, weighing.instant, weighing.offset, weighing.grams
    )
    last_revision = WeightOutcome(
        weighing.record_id * 100 + 1, "revision", PV, identity, RevisionBytes(header, body)
    )
    if weighing.status == "usable":
        outcome = last_revision
    elif weighing.status in OUTCOME_KIND:
        outcome = WeightOutcome(
            weighing.record_id * 100 + 2, OUTCOME_KIND[weighing.status], PV, "none", None
        )
    else:
        outcome = None
    return WeightEvidence(
        weighing.record_id,
        HC,
        weighing.origin,
        current,
        "conflict" if weighing.status == "conflict" else "projection",
        outcome,
        weighing.status == "failed",
        last_revision,
    )


@dataclasses.dataclass(frozen=True)
class DaySpec:
    """One synthetic local date: its weighings, all of one origin and all placed on that date."""

    local_date: date
    weighings: tuple[Weighing, ...] = ()
    positions: tuple[DeliveryPosition, ...] = POSITIONS


@dataclasses.dataclass
class Fixture:
    """A daily summary and the facts the model knows about it, independently of any decoder."""

    local_date: date
    state: str
    conditions: tuple[str, ...]
    point: WeightPoint | None
    summary: HealthSummary


# ---- Independent model of one day (derive-weight-series@1, for this file's single-origin days) ----


def day_facts(spec: DaySpec) -> tuple[str, tuple[str, ...], WeightPoint | None]:
    """The state, evidence conditions, and latest point a single-origin day must have."""
    assert all(item.local_date == spec.local_date for item in spec.weighings), spec
    usable = [item for item in spec.weighings if item.status == "usable"]
    assert len({item.origin for item in usable}) <= 1
    by_instant: dict[int, list[Weighing]] = collections.defaultdict(list)
    for item in usable:
        by_instant[item.ns].append(item)
    points, ties, standing = [], [], {}
    for ns in sorted(by_instant):
        group = by_instant[ns]
        ids = tuple(sorted(item.record_id for item in group))
        if len({item.mass for item in group}) == 1:
            points.append(WeightPoint(ns, group[0].mass, ids))
            standing.update(dict.fromkeys(ids, "contributing"))
        else:
            ties.append((ns, ids))
            standing.update(dict.fromkeys(ids, "unresolved"))
    for item in spec.weighings:
        if item.status != "usable":
            standing[item.record_id] = {
                "quarantine": "quarantined",
                "policy-pending": "policy-pending",
                "unmodeled": "unresolved",
                "failed": "failed",
                "conflict": "in-conflict",
            }[item.status]
    counts = collections.Counter(standing.values())
    if points:
        state = "partial" if set(counts) - {"contributing"} else "measured"
    elif not standing:
        state = "missing"
    else:
        state = next(
            name
            for name, present in (
                ("failed", counts["failed"]),
                ("quarantined", counts["quarantined"]),
                ("policy-pending", counts["policy-pending"]),
                ("unresolved", counts["unresolved"] or counts["in-conflict"]),
            )
            if present
        )
    conditions = set()
    if any(len(point.record_ids) >= 2 for point in points):
        conditions.add("duplicate-grouped")
    if ties:
        conditions.add("equal-time-conflict")
    if counts["in-conflict"]:
        conditions.add("source-conflict")
    latest = None
    if points and (not ties or points[-1].instant_ns > ties[-1][0]):
        latest = points[-1]
    return state, tuple(sorted(conditions)), latest


@functools.cache
def derived(spec: DaySpec) -> Fixture:
    """The day derived by the published unit, checked against this file's model before any test relies on it."""
    summary = derive_weight_series.derive_weight_series(
        local_date=spec.local_date,
        processor_version=PV,
        evidence=[evidence_of(item) for item in spec.weighings],
        policies=(),
        positions=spec.positions,
    )
    state, conditions, point = day_facts(spec)
    if (summary.header.primary_state, summary.header.evidence_conditions) != (state, conditions):
        raise AssertionError(
            f"fixture gave {summary.header.primary_state} {summary.header.evidence_conditions}"
        )
    return Fixture(spec.local_date, state, conditions, point, summary)


def at(on: date, clock: str) -> str:
    return f"{on.isoformat()}T{clock}Z"


# Day recipes: each returns a DaySpec for a date, with record identities starting at `base`.
def measured_day(on: date, base: int, grams: str = "72500.5", clock: str = "07:15:00") -> DaySpec:
    return DaySpec(
        on,
        (Weighing(base, at(on, "06:02:11.500"), "72610"), Weighing(base + 1, at(on, clock), grams)),
    )


def grouped_day(on: date, base: int) -> DaySpec:
    return DaySpec(
        on,
        (
            Weighing(base, at(on, "06:00:00")),
            Weighing(base + 1, at(on, "07:15:00"), "72499.99"),
            Weighing(base + 2, at(on, "07:15:00.000"), "72499.99"),
        ),
    )


def withheld_day(on: date, base: int) -> DaySpec:
    """The scale and the phone disagree at the last instant; an earlier weighing is resolved (Decision 2)."""
    return DaySpec(
        on,
        (
            Weighing(base, at(on, "06:02:00"), "72300.25"),
            Weighing(base + 1, at(on, "07:15:00"), "72500"),
            Weighing(base + 2, at(on, "07:15:00"), "72400"),
        ),
    )


def early_tie_day(on: date, base: int) -> DaySpec:
    return DaySpec(
        on,
        (
            Weighing(base, at(on, "06:00:00"), "72500"),
            Weighing(base + 1, at(on, "06:00:00"), "72400"),
            Weighing(base + 2, at(on, "07:15:00.000000001"), "72450.75"),
        ),
    )


def quarantine_partial_day(on: date, base: int) -> DaySpec:
    return DaySpec(
        on,
        (
            Weighing(base, at(on, "07:00:00"), "71999.5"),
            Weighing(base + 1, at(on, "08:00:00"), "72000", "quarantine"),
        ),
    )


def offset_day(on: date, base: int) -> DaySpec:
    """Local times on `on` written at other offsets: 06:00 at +05:30, and 22:30 at -05:00 (the next UTC date)."""
    early = datetime.combine(on, datetime.min.time()) + timedelta(hours=0, minutes=30)
    late = datetime.combine(on, datetime.min.time()) + timedelta(days=1, hours=3, minutes=30)
    return DaySpec(
        on,
        (
            Weighing(base, early.strftime("%Y-%m-%dT%H:%M:%SZ"), "72100.5", offset="+05:30"),
            Weighing(base + 1, late.strftime("%Y-%m-%dT%H:%M:%SZ"), "72200.5", offset="-05:00"),
        ),
    )


def missing_day(on: date, base: int) -> DaySpec:
    return DaySpec(on)


def failed_day(on: date, base: int) -> DaySpec:
    return DaySpec(on, (Weighing(base, at(on, "07:00:00"), status="failed"),))


def quarantined_day(on: date, base: int) -> DaySpec:
    return DaySpec(on, (Weighing(base, at(on, "07:00:00"), status="quarantine"),))


def policy_pending_day(on: date, base: int) -> DaySpec:
    return DaySpec(on, (Weighing(base, at(on, "07:00:00"), status="policy-pending"),))


def unresolved_day(on: date, base: int) -> DaySpec:
    return DaySpec(on, (Weighing(base, at(on, "07:00:00"), status="unmodeled"),))


def conflict_day(on: date, base: int) -> DaySpec:
    return DaySpec(on, (Weighing(base, at(on, "07:00:00"), status="conflict"),))


RECIPES = {
    "measured": measured_day,
    "grouped": grouped_day,
    "withheld": withheld_day,
    "early-tie": early_tie_day,
    "quarantine-partial": quarantine_partial_day,
    "offset": offset_day,
    "missing": missing_day,
    "failed": failed_day,
    "quarantined": quarantined_day,
    "policy-pending": policy_pending_day,
    "unresolved": unresolved_day,
    "conflict": conflict_day,
}


def day(recipe: str, on: date, base: int | None = None) -> Fixture:
    return derived(
        RECIPES[recipe](on, base if base is not None else on.toordinal() % 100_000 * 10 + 1)
    )


def week_fixtures() -> list[Fixture]:
    """Every state in one ISO week, with a gap on Saturday: measured, withheld, missing, grouped, quarantined,
    early tie, and Sunday unresolved."""
    return [
        day("measured", date(2026, 1, 12)),
        day("withheld", date(2026, 1, 13)),
        day("missing", date(2026, 1, 14)),
        day("grouped", date(2026, 1, 15)),
        day("quarantined", date(2026, 1, 16)),
        day("early-tie", date(2026, 1, 17)),
        day("unresolved", date(2026, 1, 18)),
    ]


# ---- Summaries built directly through summary-contract@1 ----

CARRIES = {
    "contributing": (True, True, True),
    "unresolved": (True, True, True),
    "in-conflict": (False, False, False),
    "policy-pending": (True, True, True),
    "failed": (False, True, False),
    "quarantined": (True, True, True),
}
STATE_EVIDENCE = {
    "measured": ("contributing",),
    "partial": ("contributing", "unresolved"),
    "missing": (),
    "failed": ("failed",),
    "quarantined": ("quarantined",),
    "policy-pending": ("policy-pending",),
    "unresolved": ("unresolved",),
}
AUTO = object()


def body_json(points, ties=(), latest=AUTO) -> dict:
    """A weight-series body in derive-weight-series@1's layout: points (ns, grams, ids), ties (ns, ids)."""

    def point(item):
        return {
            "instant": text9(item[0]),
            "record_ids": [str(n) for n in item[2]],
            "weight_grams": float(item[1]),
        }

    if latest is AUTO:
        latest = points[-1] if points and (not ties or points[-1][0] > ties[-1][0]) else None
    return {
        "latest": None if latest is None else point(latest),
        "points": [point(item) for item in points],
        "ties": [{"instant": text9(ns), "record_ids": [str(n) for n in ids]} for ns, ids in ties],
    }


def crafted(
    on: date,
    state: str = "measured",
    body=None,
    *,
    derivation: str = V1,
    processor: str = PV,
    first_id: int = 1,
    reported: tuple[str, ...] = (),
    extra: tuple[str, ...] = (),
    positions=POSITIONS,
    measure: str = "weight-series",
    record_type: str = "weight",
) -> HealthSummary:
    """A summary built by summary-contract@1 with a body this file wrote, checked to have the state asked for."""
    entries = []
    for index, standing in enumerate(STATE_EVIDENCE[state] + extra):
        has_outcome, has_processor, has_policy = CARRIES[standing]
        record_id = first_id + index
        entries.append(
            EvidenceEntry(
                record_id,
                record_id + 500,
                record_id + 9000 if has_outcome else None,
                standing,
                processor if has_processor else None,
                "none" if has_policy else None,
            )
        )
    data = encoded(body) if isinstance(body, dict) else body
    summary = build_summary(
        measure=measure,
        record_type=record_type,
        local_date=on,
        derivation_version=derivation,
        processor_version=processor,
        source_selection_policy=None,
        evidence=tuple(entries),
        reported_conditions=reported,
        positions=positions,
        body=data,
    )
    if summary.header.primary_state != state:
        raise AssertionError(f"fixture gave {summary.header.primary_state}")
    return summary


def crafted_fixture(on: date, state: str, points=(), ties=(), latest: Any = AUTO, **kw) -> Fixture:
    body = body_json(points, ties, latest) if points else None
    if latest is AUTO:
        latest = points[-1] if points and (not ties or points[-1][0] > ties[-1][0]) else None
    reported = ("equal-time-conflict",) if ties else ()
    summary = crafted(on, state, body, reported=reported, **kw)
    point = None if latest is None else WeightPoint(latest[0], float(latest[1]), tuple(latest[2]))
    return Fixture(on, state, reported, point, summary)


def with_body(summary: HealthSummary, body: bytes | None, *, digest=AUTO) -> HealthSummary:
    """The summary with other body bytes; its header's digest follows them unless `digest` is given."""
    header = dataclasses.replace(
        summary.header,
        body_sha256=(None if body is None else sha(body)) if digest is AUTO else digest,
    )
    return dataclasses.replace(summary, header=header, body_bytes=body)


def with_header(summary: HealthSummary, **changes) -> HealthSummary:
    return dataclasses.replace(summary, header=dataclasses.replace(summary.header, **changes))


# ---- Independent model of R8-R10 ----


def model_entries(fixtures, publications) -> tuple[tuple[WeightDay, ...], WeightDay | None]:
    entries = tuple(
        WeightDay(
            fixture.local_date,
            fixture.state,
            fixture.conditions,
            tuple(name for name in PUBLICATION_NAMES if name in set(given)),
            fixture.point if fixture.state in VALUED else None,
        )
        for fixture, given in zip(fixtures, publications, strict=True)
    )
    with_point = [entry for entry in entries if entry.point is not None]
    return entries, (with_point[-1] if with_point else None)


def range_days(fixtures, publications=None) -> list[RangeDay]:
    publications = [()] * len(fixtures) if publications is None else publications
    return [
        RangeDay(fixture.summary, given)
        for fixture, given in zip(fixtures, publications, strict=True)
    ]


def on_date(days, *items) -> list[RangeDay]:
    """The days with each item in place of the given day of its own local date."""
    out = list(days)
    for item in items:
        on = item.summary.header.local_date
        out[next(i for i, given in enumerate(out) if given.summary.header.local_date == on)] = item
    return out


def expected_range(period: RangePeriod, fixtures, publications=None) -> WeightRange:
    """The model's entries and latest, with summarize_range's own result for the same days (R5)."""
    publications = [()] * len(fixtures) if publications is None else publications
    entries, latest = model_entries(fixtures, publications)
    summary = summarize_range(
        measure="weight-series",
        record_type="weight",
        period=period,
        days=[RangeDay(f.summary, tuple(p)) for f, p in zip(fixtures, publications, strict=True)],
    )
    return WeightRange(COMPOSITION, summary, entries, latest)


def compose(period: RangePeriod, days) -> WeightRange:
    return compose_weight_range(period=period, days=days)


# ---- Generated ranges of every period kind ----

GEN_RECIPES = tuple(RECIPES)


def generated_periods() -> list[RangePeriod]:
    return [
        preset_period(7, date(2026, 1, 18)),
        preset_period(30, date(2026, 3, 2)),
        preset_period(90, date(2027, 1, 20)),
        last_year_period(date(2028, 3, 1)),
        calendar_year_period(2028, date(2029, 1, 5)),
        calendar_month_period(2028, 2, date(2028, 5, 1)),
        iso_week_period(2026, 53, date(2027, 1, 10)),
        custom_period(date(2026, 12, 20), date(2027, 1, 10), date(2027, 1, 10)),
        custom_period(date(2030, 6, 1), date(2030, 6, 1), date(2030, 6, 1)),
    ]


def period_dates(period: RangePeriod) -> list[date]:
    return [
        date.fromordinal(n)
        for n in range(period.first_date.toordinal(), period.last_date.toordinal() + 1)
    ]


def generated_range(period: RangePeriod, seed: int, density: float = 0.7):
    rng = random.Random(seed)
    fixtures, publications = [], []
    for index, on in enumerate(period_dates(period)):
        if rng.random() > density:
            continue
        recipe = rng.choice(GEN_RECIPES)
        fixtures.append(day(recipe, on, 10 + 10 * index))
        given = rng.sample(PUBLICATION_NAMES, rng.choice((0, 0, 0, 1, 2)))
        publications.append(
            rng.choice((list, tuple, set, frozenset))(given + given[: rng.choice((0, 1))])
        )
    return fixtures, publications


# ---- Scenarios shared by the subprocess tests ----


def scenario_inputs() -> list[tuple[RangePeriod, object]]:
    """Ranges whose results are compared across processes and runs: valid ones and one of each refusal."""
    week = week_fixtures()
    publications = [
        frozenset({"refresh-failed", "conflicted"}),
        ["superseded", "superseded"],
        (),
        {"newer-evidence-pending", "reconciliation-pending"},
        (),
        frozenset(PUBLICATION_NAMES),
        ["conflicted"],
    ]
    good = tuple(range_days(week, publications))
    gen_period = generated_periods()[1]
    gen_fixtures, gen_publications = generated_range(gen_period, 4_001)
    measured = week[0].summary
    out: list[tuple[RangePeriod, object]] = [
        (WEEK, good),
        (WEEK, ()),
        (gen_period, tuple(range_days(gen_fixtures, gen_publications))),
        (preset_period(7, date(2026, 1, 18)), good[2:5]),
        # Refusals: phase 1, range, derivation, and each body fault.
        (WEEK, ""),
        (
            WEEK,
            (RangeDay(with_header(measured, local_date=datetime(2026, 1, 12, tzinfo=UTC)), ()),)
            + good[1:],
        ),
        (WEEK, good[::-1]),
        (
            WEEK,
            good[:3]
            + (RangeDay(with_header(week[3].summary, derivation_version=V2), ()),)
            + good[4:],
        ),
        (
            WEEK,
            (
                RangeDay(
                    with_body(
                        measured, week[3].summary.body_bytes, digest=measured.header.body_sha256
                    ),
                    (),
                ),
            )
            + good[1:],
        ),
        (WEEK, good[:2] + (RangeDay(with_body(week[2].summary, b"{}"), ()),) + good[3:]),
        (
            WEEK,
            (RangeDay(with_body(measured, some(measured.body_bytes).replace(b",", b", ")), ()),)
            + good[1:],
        ),
        (WEEK, good[:1] + (RangeDay(measured_withheld(date(2026, 1, 13)), ()),) + good[2:]),
    ]
    return out


def measured_withheld(on: date) -> HealthSummary:
    """A measured day whose latest point is withheld: a body derive-weight-series@1 can never give."""
    base = epoch_ns(at(on, "06:00:00"))
    return crafted(
        on,
        "measured",
        body_json([(base, 72000.5, (1,))], [(base + 3_600 * 10**9, (2, 3))]),
        extra=("contributing",),
    )


def render(value):
    """A value as plain JSON data, read through its public dataclass fields: never a dependency's repr text."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {item.name: render(getattr(value, item.name)) for item in dataclasses.fields(value)}
    if isinstance(value, (tuple, list)):
        return [render(item) for item in value]
    if type(value) is date:
        return value.isoformat()
    if type(value) is datetime:
        return value.isoformat()
    if type(value) is float:
        return value.hex()
    return value


def plain(result: WeightRange) -> list:
    def point(value):
        return (
            None
            if value is None
            else [value.instant_ns, value.weight_grams.hex(), list(value.record_ids)]
        )

    return [
        result.composition_version,
        render(result.range_summary),
        [
            [
                entry.local_date.isoformat(),
                entry.primary_state,
                list(entry.evidence_conditions),
                list(entry.publication_conditions),
                point(entry.point),
            ]
            for entry in result.days
        ],
        None
        if result.latest is None
        else [some(result.latest).local_date.isoformat(), point(some(result.latest).point)],
    ]


def scenario_text(inputs=None) -> str:
    """Every scenario composed, rendered as text for comparison across processes and runs."""
    out = []
    for period, days in scenario_inputs() if inputs is None else inputs:
        try:
            out.append(plain(compose(period, days)))
        except WeightRangeFailure as failure:
            out.append(list(failure.args))
    return json.dumps(out)


def run_python(code: str, env_updates: dict[str, str]) -> tuple[str, str]:
    env = dict(os.environ)
    env.update(env_updates)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(HERE), env.get("PYTHONPATH", "")]))
    done = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(ROOT),
        timeout=600,
    )
    if done.returncode != 0:
        raise AssertionError(f"subprocess failed ({done.returncode}):\n{done.stderr[-3000:]}")
    return done.stdout, done.stderr


# ---- Stand-ins for the dependency calls (R5, R7, R14) ----


class Spy:
    """Calls through to the original, recording each call; `behaviour` may replace the call."""

    def __init__(self, original, behaviour=None) -> None:
        self.original, self.behaviour, self.calls, self.raised, self.bound = (
            original,
            behaviour,
            [],
            [],
            [],
        )
        self.prepared = None

    def prepare(self) -> None:
        """Build and check the exception this stand-in will raise, before the operation runs."""
        self.calls, self.raised, self.bound, self.prepared = [], [], [], None
        factory = getattr(self.behaviour, "factory", None)
        if factory is not None:
            self.prepared = factory()
            if not isinstance(self.prepared, BaseException):
                raise TypeError(type(self.prepared).__name__)

    def __call__(self, *args, **kwargs):
        # One-shot iterables are read once here, so the record and the original call see the same values.
        args = tuple(list(a) if isinstance(a, collections.abc.Iterator) else a for a in args)
        kwargs = {
            k: list(v) if isinstance(v, collections.abc.Iterator) else v for k, v in kwargs.items()
        }
        self.calls.append((args, kwargs))
        # Each call is read through the published signature, so any spelling it accepts records the same arguments.
        self.bound.append(dict(inspect.signature(self.original).bind(*args, **kwargs).arguments))
        if self.behaviour is None:
            return self.original(*args, **kwargs)
        return self.behaviour(self, args, kwargs)


class raising:
    """Raise `factory()` on call number `at`, with the call's own input and a marker as its context."""

    def __init__(self, factory, at: int = 1) -> None:
        self.factory, self.at = factory, at

    def __call__(self, spy: Spy, args, kwargs):
        if len(spy.calls) != self.at:
            return spy.original(*args, **kwargs)
        try:
            raise ValueError(MARKER_TEXT, args, kwargs)
        except ValueError:
            exception = spy.prepared if spy.prepared is not None else self.factory()
            spy.raised.append(exception)
            raise exception  # noqa: B904 - the injected refusal deliberately carries the call's input as context


def returning(change, at: int = 1):
    """Return `change(result)` instead of the original's result on call number `at`."""

    def behave(spy: Spy, args, kwargs):
        result = spy.original(*args, **kwargs)
        return change(result) if len(spy.calls) == at else result

    return behave


@contextlib.contextmanager
def replaced(module, name: str, replacement):
    original = getattr(module, name)
    setattr(module, name, replacement)
    try:
        yield
    finally:
        setattr(module, name, original)


def range_spy(behaviour=None) -> tuple[object, str, Spy]:
    return (
        range_summary_contract,
        "summarize_range",
        Spy(range_summary_contract.summarize_range, behaviour),
    )


def decoded(spy: Spy) -> list:
    """The summary each decoder call was given, however the call spelled it."""
    return [arguments["summary"] for arguments in spy.bound]


def decoder_spy(behaviour=None) -> tuple[object, str, Spy]:
    return (
        derive_weight_series,
        "decode_weight_series_body",
        Spy(derive_weight_series.decode_weight_series_body, behaviour),
    )


def own_exception_classes() -> list[type]:
    """This module's public failure and every private exception class it defines."""
    return [
        value
        for value in vars(unit).values()
        if isinstance(value, type)
        and issubclass(value, BaseException)
        and value.__module__ == unit.__name__
    ]


def forged_classes() -> list[type]:
    return own_exception_classes() + [RangeSummaryFailure, WeightSeriesFailure]


DEPENDENCY_MODULES = ("range_summary_contract", "derive_weight_series", "summary_contract")


PACKAGE = "activity_tracker_portal"


def is_private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


OTHER = ("other",)
SHADOWED_BUILTINS = ("getattr", "hasattr", "setattr", "delattr", "vars", "__import__")


def static_access(
    source: str, own: str = "compose_weight_range"
) -> tuple[set[str], list[str], list[str]]:
    """The package modules a source names, each private name of a package module it reaches with certainty, and
    what it leaves to implementation review.

    The rule needs no model of scope or execution order. A name is a certain alias of a module only if every
    binding of that name anywhere in the file, in any scope, binds that same module: `import M as N`,
    `from pkg import mod as N`, a simple assignment `N = <certain alias>` or `N = activity_tracker_portal.mod`,
    or `N = importlib.import_module(<literal>)` or an equivalent literal `__import__`. Any other binding of the
    name anywhere (a parameter, another assignment, a for, with, except, or walrus target, a def or class, a
    comprehension variable, a match capture, `del`, a `global` or `nonlocal` declaration, or an import of
    anything else) makes it uncertain, and nothing is said about it.

    Refused: `N._x` on a certain alias or on the fully qualified `activity_tracker_portal.mod._x`; `getattr`,
    `hasattr`, `setattr`, or `delattr` of a certain alias with a literal private name; `vars(N)[...]`,
    `vars(N).get(...)`, and `N.__dict__` with a literal private key; static imports of a private name or a
    private package module, absolute or relative; and literal dynamic imports through `importlib.import_module`
    or `__import__` (or a certain alias of them, `importlib`, or `builtins`) that resolve to a private package
    module, or whose literal `fromlist` names a private entry of a package module. A relative name is resolved
    only against a literal anchor. Imports of the unit's own module are always permitted.

    Left to review: uncertain names, non-literal arguments, non-literal anchors such as `globals()`, star imports,
    and `exec` or `eval`.
    """
    tree = ast.parse(source)
    modules: set[str] = set()
    findings: list[str] = []
    deferred: list[str] = []
    bindings: dict[str, list] = {}

    def project(name) -> bool:
        return isinstance(name, str) and (name == PACKAGE or name.startswith(PACKAGE + "."))

    def own_module(dotted: str) -> bool:
        parts = dotted.split(".")
        return len(parts) >= 2 and parts[1] == own

    def note(dotted: str) -> None:
        """A package module the source names; refused when any part of its path is private."""
        parts = dotted.split(".")
        if len(parts) >= 2 and parts[1] != own:
            modules.add(parts[1])
            if any(is_private(part) for part in parts[1:]):
                findings.append("private module " + dotted)

    def bind(name: str, value) -> None:
        bindings.setdefault(name, []).append(value)

    def bind_target(target) -> None:
        """The names an assignment, `del`, loop, or `with` target binds: a Name, reached only through Tuple,
        List, and Starred. An Attribute or Subscript target binds no name."""
        if isinstance(target, ast.Name):
            bind(target.id, OTHER)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for item in target.elts:
                bind_target(item)
        elif isinstance(target, ast.Starred):
            bind_target(target.value)

    # Every binding of every name, anywhere in the file.
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bind(node.name, OTHER)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.TypeAlias)):
            # PEP 695 type parameters: TypeVar, ParamSpec, and TypeVarTuple names.
            for parameter in node.type_params:
                if isinstance(parameter, (ast.TypeVar, ast.ParamSpec, ast.TypeVarTuple)):
                    bind(parameter.name, OTHER)
        if isinstance(node, ast.TypeAlias):
            bind_target(node.name)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            arguments = node.args
            for arg in [
                *arguments.posonlyargs,
                *arguments.args,
                *arguments.kwonlyargs,
                *(a for a in (arguments.vararg, arguments.kwarg) if a is not None),
            ]:
                bind(arg.arg, OTHER)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            for name in node.names:
                bind(name, OTHER)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if project(alias.name):
                    note(alias.name)
                    if alias.asname:
                        bind(alias.asname, ("module", alias.name))
                    else:
                        bind(PACKAGE, ("module", PACKAGE))
                elif alias.name in ("importlib", "builtins"):
                    bind(alias.asname or alias.name, ("std", alias.name))
                else:
                    bind(alias.asname or alias.name.split(".")[0], OTHER)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                # Relative imports always resolve against the package itself.
                base = PACKAGE + ("." + node.module if node.module else "")
            elif project(node.module):
                base = node.module
            else:
                base = None
            for alias in node.names:
                local = alias.asname or alias.name
                if alias.name == "*":
                    if base is not None:
                        note(base)
                        deferred.append(f"star import from {base}")
                    continue
                if base is None:
                    if node.module == "importlib" and alias.name == "import_module":
                        bind(local, ("import_module",))
                    elif node.module == "builtins":
                        bind(local, ("builtin", alias.name))
                    else:
                        bind(local, OTHER)
                elif base == PACKAGE:
                    if own_module(PACKAGE + "." + alias.name):
                        bind(local, ("module", PACKAGE + "." + alias.name))
                        continue
                    note(PACKAGE + "." + alias.name)
                    bind(local, ("module", PACKAGE + "." + alias.name))
                else:
                    note(base)
                    if is_private(alias.name) and not own_module(base):
                        findings.append(f"import {alias.name} from {base}")
                    bind(local, OTHER)
        elif isinstance(node, ast.Assign):
            if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                bind(node.targets[0].id, ("expr", node.value))
            else:
                for target in node.targets:
                    bind_target(target)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            bind_target(node.target)
        elif isinstance(node, ast.NamedExpr):
            bind(node.target.id, OTHER)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            bind_target(node.target)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if item.optional_vars is not None:
                    bind_target(item.optional_vars)
        elif isinstance(node, ast.ExceptHandler):
            if node.name:
                bind(node.name, OTHER)
        elif isinstance(node, ast.Delete):
            for target in node.targets:
                bind_target(target)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)):
            if node.name:
                bind(node.name, OTHER)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            bind(node.rest, OTHER)

    resolving: set[str] = set()

    def name_value(name: str):
        if name not in bindings:
            return ("builtin", name)
        if name in resolving:
            return OTHER
        resolving.add(name)
        try:
            values = [
                evaluate(value[1]) if value[0] == "expr" else value for value in bindings[name]
            ]
        finally:
            resolving.discard(name)
        if all(value == values[0] for value in values) and values[0] != OTHER:
            return values[0]
        if any(value[0] in ("module", "import_module", "builtin", "std") for value in values):
            deferred.append(f"uncertain name {name}")
        return OTHER

    def argument(call: ast.Call, index: int, keyword: str):
        if any(isinstance(a, ast.Starred) for a in call.args) or any(
            k.arg is None for k in call.keywords
        ):
            return "unknown"
        if len(call.args) > index:
            return call.args[index]
        return next((k.value for k in call.keywords if k.arg == keyword), None)

    def literal_text(expr):
        return (
            expr.value if isinstance(expr, ast.Constant) and isinstance(expr.value, str) else None
        )

    def literal_names(expr):
        """A literal fromlist: a tuple, list, or set display of string literals, or None or an empty display.
        Any other shape, such as `fromlist=False`, is not literal."""
        if expr is None or (isinstance(expr, ast.Constant) and expr.value is None):
            return ()
        if isinstance(expr, (ast.Tuple, ast.List, ast.Set)) and all(
            literal_text(e) is not None for e in expr.elts
        ):
            return tuple(literal_text(e) for e in expr.elts)
        return None

    def literal_anchor(expr):
        """The package named by a fully literal `globals` mapping, such as {"__package__": "activity_tracker_portal"}:
        a dict display whose keys and values are all literals, with no `**` unpack."""
        if not isinstance(expr, ast.Dict):
            return None
        if any(key is None or not isinstance(key, ast.Constant) for key in expr.keys):
            return None
        if not all(isinstance(value, ast.Constant) for value in expr.values):
            return None
        for key, value in zip(expr.keys, expr.values, strict=True):
            if literal_text(key) == "__package__" and literal_text(value) is not None:
                return literal_text(value)
        return None

    def import_call(call: ast.Call):
        """(imported module names, refused entries, returned module) for a literal dynamic import, else None."""
        function = evaluate(call.func)
        if function == ("import_module",):
            name_node, package_node = argument(call, 0, "name"), argument(call, 1, "package")
            if "unknown" in (name_node, package_node):
                deferred.append("dynamic import with unpacked arguments")
                return None
            name = literal_text(name_node) if name_node is not None else None
            if name is None:
                deferred.append("dynamic import with a non-literal name")
                return None
            if name.startswith("."):
                package = literal_text(package_node) if package_node is not None else None
                if package is None:
                    deferred.append(f"relative import {name} without a literal anchor")
                    return None
                try:
                    name = importlib.util.resolve_name(name, package)
                except ImportError, ValueError:
                    deferred.append(f"relative import {name} that cannot be resolved")
                    return None
            return [name], [], name
        if function == ("builtin", "__import__"):
            nodes = [
                argument(call, index, keyword)
                for index, keyword in ((0, "name"), (1, "globals"), (3, "fromlist"), (4, "level"))
            ]
            if "unknown" in nodes:
                deferred.append("dynamic import with unpacked arguments")
                return None
            name_node, globals_node, fromlist_node, level_node = nodes
            name = literal_text(name_node) if name_node is not None else None
            level = (
                0
                if level_node is None
                else (level_node.value if isinstance(level_node, ast.Constant) else None)
            )
            fromlist = literal_names(fromlist_node)
            if (
                name is None
                or type(level) is not int
                or level < 0
                or fromlist is None
                or (globals_node is not None and level > 0 and literal_anchor(globals_node) is None)
            ):
                deferred.append("dynamic import with a non-literal argument")
                return None
            try:
                if level > 0:
                    anchor = literal_anchor(globals_node)
                    if anchor is None:
                        deferred.append(f"relative import {name} without a literal anchor")
                        return None
                    head = name.split(".")[0] if name else ""
                    name = (
                        importlib.util.resolve_name("." * level + name, anchor) if name else anchor
                    )
                    returned = (
                        name
                        if fromlist
                        else importlib.util.resolve_name("." * level + head, anchor)
                    )
                else:
                    returned = name if fromlist else name.split(".")[0]
            except ImportError, ValueError:
                deferred.append(f"relative import {name} that cannot be resolved")
                return None
            # A literal fromlist entry of the package itself imports that package module.
            imported = [name] + [
                f"{name}.{entry}"
                for entry in fromlist
                if name == PACKAGE and not (entry.startswith("__") and entry.endswith("__"))
            ]
            refused = [
                f"{name}.{entry}"
                for entry in fromlist
                if project(name) and is_private(entry) and not own_module(f"{name}.{entry}")
            ]
            return imported, refused, returned
        return None

    def evaluate(expr):
        if isinstance(expr, ast.Name):
            return name_value(expr.id)
        if isinstance(expr, ast.Attribute):
            base = evaluate(expr.value)
            if base == ("module", PACKAGE):
                return ("module", PACKAGE + "." + expr.attr)
            if base == ("std", "importlib") and expr.attr == "import_module":
                return ("import_module",)
            if base == ("std", "builtins"):
                return ("builtin", expr.attr)
            return OTHER
        if isinstance(expr, ast.Call):
            result = import_call(expr)
            if result and project(result[2]):
                return ("module", result[2])
        return OTHER

    def module_name(expr):
        value = evaluate(expr)
        return value[1] if value[0] == "module" else None

    def foreign(module) -> bool:
        return module is not None and module != PACKAGE and not own_module(module)

    def namespace_of(expr):
        """The module whose namespace `vars(module)` or `module.__dict__` is."""
        if isinstance(expr, ast.Call) and evaluate(expr.func) == ("builtin", "vars") and expr.args:
            return module_name(expr.args[0])
        if isinstance(expr, ast.Attribute) and expr.attr == "__dict__":
            return module_name(expr.value)
        return None

    def constant(expr) -> str:
        return literal_text(expr) or ""

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            base = module_name(node.value)
            if base == PACKAGE:
                note(PACKAGE + "." + node.attr)
            elif base is not None:
                note(base)
            if is_private(node.attr) and foreign(base):
                findings.append(f"{base}.{node.attr}")
        elif isinstance(node, ast.Call):
            function = evaluate(node.func)
            if function in (("builtin", "exec"), ("builtin", "eval")):
                deferred.append(f"{function[1]} call")
            result = import_call(node)
            if result:
                for name in result[0]:
                    if project(name):
                        note(name)
                for entry in result[1]:
                    findings.append(f"private fromlist entry {entry}")
            if (
                function
                in (
                    ("builtin", "getattr"),
                    ("builtin", "hasattr"),
                    ("builtin", "setattr"),
                    ("builtin", "delattr"),
                )
                and len(node.args) >= 2
                and foreign(module_name(node.args[0]))
                and is_private(constant(node.args[1]))
            ):
                findings.append(
                    f"{function[1]}({module_name(node.args[0])}, {constant(node.args[1])})"
                )
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr in ("get", "pop", "setdefault", "__getitem__")
                and foreign(namespace_of(node.func.value))
                and node.args
                and is_private(constant(node.args[0]))
            ):
                findings.append(
                    f"namespace of {namespace_of(node.func.value)}: {constant(node.args[0])}"
                )
        elif (
            isinstance(node, ast.Subscript)
            and foreign(namespace_of(node.value))
            and is_private(constant(node.slice))
        ):
            findings.append(f"namespace of {namespace_of(node.value)}: {constant(node.slice)}")
    return modules, findings, sorted(set(deferred))


# Sources the static check must refuse.
PRIVATE_CONTROLS: tuple[str, ...] = (
    "from .summary_contract import _load_object",
    "from activity_tracker_portal.summary_contract import _encode as encode",
    "from . import summary_contract as s\ns._encode({})",
    "from activity_tracker_portal import derive_weight_series as d\nd._require",
    "import activity_tracker_portal.derive_weight_series\nactivity_tracker_portal.derive_weight_series._failure_boundary",
    "import activity_tracker_portal.summary_contract as sc\nsc._digest",
    "from . import summary_contract\ngetattr(summary_contract, '_encode')",
    "from . import range_summary_contract\nvars(range_summary_contract)['_require_input']",
    "from . import summary_contract\nsummary_contract.__dict__.get('_load_object')",
    "from ._interpret_projection_json import _number",
    "import activity_tracker_portal._interpret_projection_json",
    "import importlib\nimportlib.import_module('activity_tracker_portal._interpret_projection_json')",
    "__import__('activity_tracker_portal.summary_contract').summary_contract._encode",
    "from . import summary_contract\nsc = summary_contract\nsc._encode({})",
    "from . import summary_contract\n_SC = summary_contract\ndef f():\n    return _SC._encode({})",
    "from importlib import import_module as _load_module\n_load_module('activity_tracker_portal._interpret_projection_json')",
    "import importlib as il\nil.import_module('activity_tracker_portal._interpret_projection_json')",
    "from importlib import import_module\nimport_module('._interpret_projection_json', 'activity_tracker_portal')",
    "__import__('activity_tracker_portal._interpret_projection_json')",
    "import importlib\n_load = importlib.import_module\n_load('activity_tracker_portal._interpret_projection_json')",
    "from . import summary_contract as s\ndef f():\n    def g():\n        return s._encode\n    return g",
    "from . import summary_contract as s\nclass C:\n    x = s._encode",
    "from . import summary_contract as s\n[s._encode for _ in ()]",
    "import activity_tracker_portal\nactivity_tracker_portal.summary_contract._encode",
    "def f():\n    from . import derive_weight_series as d\n    return d._require",
    "from . import summary_contract\nalias = summary_contract\nsecond = alias\nsecond._encode",
    "import activity_tracker_portal as root\nroot.summary_contract._digest",
    "from importlib import import_module as _load_module\n"
    "_load_module(name='activity_tracker_portal._interpret_projection_json')",
    "from importlib import import_module as _load_module\n"
    "_shared = _load_module(name='activity_tracker_portal.summary_contract')\n_lookup = _shared._encode",
    "from importlib import import_module\nimport_module(name='activity_tracker_portal._interpret_projection_json')",
    "from builtins import __import__ as _load\n_load('activity_tracker_portal._interpret_projection_json')",
    "import builtins\nbuiltins.__import__('activity_tracker_portal._interpret_projection_json')",
    "from importlib import import_module\n"
    "import_module(name='._interpret_projection_json', package='activity_tracker_portal')",
    "x = __import__('activity_tracker_portal.summary_contract', fromlist=['HealthSummary'])\nx._encode",
    "x = __import__('activity_tracker_portal.summary_contract')\nx.summary_contract._encode",
    "__import__(name='activity_tracker_portal.summary_contract', fromlist=('x',))._digest",
    "class C:\n    from . import summary_contract as reader\n    digest = reader._digest",
    # Round 4: literal private entries in a package fromlist (Weight M01; Heart Rate 5; Sleep 3).
    "__import__('activity_tracker_portal', fromlist=('_interpret_projection_json',))",
    "__import__('activity_tracker_portal', None, None, ['_interpret_nested_time'])",
    "import builtins\nbuiltins.__import__(name='activity_tracker_portal.summary_contract', fromlist=('_encode',))",
    "__import__('summary_contract', {'__package__': 'activity_tracker_portal'}, None, ('_encode',), 1)",
    "from activity_tracker_portal import _interpret_projection_json",
    "from . import _interpret_projection_json",
)
# Equivalent sources it must allow, including every conforming source the approver supplied through round 4.
PUBLIC_CONTROLS: tuple[str, ...] = (
    "from activity_tracker_portal.summary_contract import HealthSummary as _HealthSummary\n_HealthSummary",
    "from .summary_contract import HealthSummary as _HealthSummary\n_HealthSummary",
    "from . import summary_contract\nsummary_contract.__name__\nsummary_contract.HealthSummary",
    "import hashlib\nhashlib._hashlib\ndef _own():\n    return _own\nclass _Refusal(Exception):\n    pass",
    "import activity_tracker_portal.compose_weight_range as me\nme._Refusal",
    "from . import summary_contract as state\nclass _Refusal(Exception):\n    _index = 0\n"
    "def f():\n    try:\n        pass\n    except _Refusal as state:\n        return state._index\n"
    "def g():\n    return state.HealthSummary",
    "from . import range_summary_contract as failure\nclass _Own:\n    _name = 1\n"
    "def g():\n    failure = _Own()\n    return failure._name",
    "def a():\n    from . import summary_contract as reader\n    return reader.HealthSummary\n"
    "def b(reader):\n    return reader._dates\n"
    "def c():\n    from .compose_weight_range import _helper\n    return _helper()",
    "def v():\n    from . import summary_contract as reader\n    return reader.HealthSummary\n"
    "def w(reader, text):\n    return reader._read(text)",
    "from . import summary_contract as s\ndef f():\n    for s in ():\n        pass\n    return s._x",
    "from . import summary_contract as s\ndef f():\n    with open('x') as s:\n        return s._x",
    "from . import summary_contract as s\ndef f():\n    if (s := object()):\n        return s._x",
    "from . import summary_contract as s\n[s._x for s in ()]",
    "from . import summary_contract as s\nlambda s: s._x",
    "from . import summary_contract as s\ndef f():\n    def s():\n        pass\n    return s._x",
    "from . import summary_contract as s\ndef f():\n    import json as s\n    return s._x",
    "from . import summary_contract as s\ndef f(value):\n    match value:\n        case s:\n            return s._x",
    "from importlib import import_module as _load\n_load('activity_tracker_portal.summary_contract').HealthSummary",
    "from . import summary_contract\ndef f(flag):\n    m = summary_contract if flag else None\n    return m._x",
    "from . import summary_contract\ndef f(flag):\n    if flag:\n        m = summary_contract\n    else:\n        m = object()\n    return m._x",
    "from importlib import import_module\n_re_compiler = import_module('._compiler', package='re')",
    "from importlib import import_module\nimport_module('._parser', 're')",
    "from importlib import import_module\nimport_module(name='._parser', package='re')._parse",
    "class _Recipe:\n    def _weight(self):\n        return 'weight'\n_recipe = _Recipe()\n"
    "class _Reader:\n    record_type = _recipe._weight()\n    from . import summary_contract as _recipe",
    "class _Local:\n    @staticmethod\n    def _digest(data):\n        return data\nreader = _Local\n"
    "class _Tools:\n    digest = staticmethod(reader._digest)\n    from . import summary_contract as reader",
    "from . import summary_contract as _summary\nclass _Decimal:\n    def _read(self, text):\n        return text\n"
    "def _ns(text):\n    reader = _summary\n    def parse():\n        nonlocal reader\n        reader = _Decimal()\n"
    "        return reader._read(text)\n    return parse()",
    "from . import summary_contract as _summary\nclass _Decimal:\n    def _read(self, text):\n        return text\n"
    "reader = _summary\ndef parse(text):\n    global reader\n    reader = _Decimal()\n    return reader._read(text)",
    # Round 4: the approver's conforming sources (Weight C01-C04; Steps 1, 2; Sleep 1, 2; Heart Rate D01, D03, D05).
    "class _Own:\n    @staticmethod\n    def _digest(data):\n        return data\nreader = _Own\n"
    "class _Tools:\n    saved = reader\n    from . import summary_contract as reader\n    digest = saved._digest",
    "class _Own:\n    @staticmethod\n    def _digest(data):\n        return data\nreader = _Own\n"
    "class _Tools:\n    if False:\n        from . import summary_contract as reader\n    digest = reader._digest",
    "class _Own:\n    @staticmethod\n    def _digest(data):\n        return data\n"
    "def f():\n    from . import summary_contract as reader\n    class _Install:\n        nonlocal reader\n"
    "        reader = _Own\n    return reader._digest",
    "from . import summary_contract as reader\nclass _Own:\n    @staticmethod\n    def _digest(data):\n        return data\n"
    "class _Install:\n    global reader\n    reader = _Own\nreader._digest",
    "from . import summary_contract as _summary\nclass _Own:\n    def _read(self, text):\n        return text\n"
    "def f(summary):\n    reader = _summary\n    def install():\n        nonlocal reader\n        reader = _Own()\n"
    "        return True\n    if install():\n        return reader._read(summary)",
    "this = __import__('compose_weight_range', globals(), None, ('x',), 1)\nthis._read('1')",
    "this = __import__('compose_weight_range', globals(), level=1)\nthis._vectors(())",
    "from . import summary_contract as _summary\nclass _Own:\n    def _read(self, text):\n        return text\n"
    "def f(text):\n    reader = None\n    def g():\n        nonlocal reader\n        reader = _summary\n"
    "        h()\n        return reader._read(text)\n    def h():\n        nonlocal reader\n        reader = _Own()\n"
    "    return g()",
    "this = __import__('compose_weight_range', {'__package__': 'activity_tracker_portal'}, None, (), 1)\n"
    "this._vectors(())",
    "__import__('activity_tracker_portal', fromlist=('summary_contract',)).summary_contract.HealthSummary",
)
# Round 5: sources the static check must refuse.
PRIVATE_CONTROLS += (
    # Certain builtins, unbound or bound only to the builtin itself (Heart Rate P02, P03).
    "imp = __import__\nimp('activity_tracker_portal.summary_contract', fromlist=('_digest',))",
    "from builtins import getattr\nfrom . import summary_contract\ngetattr(summary_contract, '_digest')",
    "import builtins\nfrom . import summary_contract\nbuiltins.getattr(summary_contract, '_digest')",
    "from builtins import vars as v\nfrom . import summary_contract\nv(summary_contract)['_encode']",
    "from builtins import __import__ as load\nload('activity_tracker_portal', fromlist=('_interpret_nested_time',))",
    # A subscript target binds no name (Steps 1).
    "from . import summary_contract\ntable = {}\ntable[summary_contract.HealthSummary] = summary_contract._encode",
    "from . import summary_contract\nobject().attr = 1\nsummary_contract.attr = 1\nsummary_contract._encode",
)
# Round 5: sources it must allow.
PUBLIC_CONTROLS += (
    # A Python 3.14 type alias shadows a dependency alias while checking its own attributes (Weight V02).
    "from . import summary_contract as _reader\ndef f():\n    type _reader = bytes\n    return hasattr(_reader, '_digest')",
    # Shapes that are not fully literal are left to review and never raise (Steps 2; Sleep 2; Heart Rate 2).
    "anchor = {}\nthis = __import__('compose_weight_range', {'__package__': 'x', **anchor}, None, ('_read',), 1)\n"
    "this._read('1')",
    "__import__('activity_tracker_portal.summary_contract', fromlist=False)",
    "__import__('activity_tracker_portal.summary_contract', None, None, ('x',), True)",
    "args = ()\n__import__(*args)",
    "options = {}\nfrom importlib import import_module\nimport_module('activity_tracker_portal._x', **options)",
    "__import__('x', {'__package__': 'activity_tracker_portal'}, None, (), 9)",
    "from importlib import import_module\nimport_module('...x', 'a')",
    "__import__('activity_tracker_portal', fromlist=('__version__',))",
)
# Round 5: package modules a literal fromlist imports (Weight V01).
MODULE_CONTROLS = (
    ("__import__('activity_tracker_portal', fromlist=('interpret_steps',))", {"interpret_steps"}),
    (
        "__import__('activity_tracker_portal', fromlist=('compose_weight_range', 'summary_contract'))",
        {"summary_contract"},
    ),
    (
        "import builtins\nbuiltins.__import__('activity_tracker_portal', None, None, ['range_summary_contract'])",
        {"range_summary_contract"},
    ),
)
# Round 5: one source for each binding form; each makes `_reader` uncertain.
BINDING_FORMS = (
    "type _reader = bytes",
    "def f[_reader](): pass",
    "class C[*_reader]: pass",
    "type T[**_reader] = int",
    "match 1:\n    case _reader: pass",
    "match [1]:\n    case [*_reader]: pass",
    "match {}:\n    case {**_reader}: pass",
    "match 1:\n    case int() as _reader: pass",
    "(_reader := 1)",
    "try:\n    pass\nexcept Exception as _reader:\n    pass",
    "for _reader in ():\n    pass",
    "async def g():\n    async for _reader in h():\n        pass",
    "with open('x') as _reader:\n    pass",
    "async def g():\n    async with h() as _reader:\n        pass",
    "[1 for _reader in ()]",
    "def _reader(): pass",
    "async def _reader(): pass",
    "class _reader: pass",
    "def f(_reader, /): pass",
    "def f(_reader): pass",
    "def f(*_reader): pass",
    "def f(*, _reader): pass",
    "def f(**_reader): pass",
    "lambda _reader: 1",
    "import json as _reader",
    "from json import loads as _reader",
    "def f():\n    global _reader",
    "def f():\n    _reader = 1\n    def g():\n        nonlocal _reader",
    "_reader, other = 1, 2",
    "[*_reader] = [1]",
    "del _reader",
    "_reader += 1",
    "_reader: int = 1",
)


# Refused in round 2 or 3 by flow analysis, now uncertain and left to review.
DEFERRED_CONTROLS = (
    "__import__('_interpret_projection_json', globals(), None, (), 1)",
    "def outer(cs):\n    reader = None\n    def normalize():\n        nonlocal reader\n"
    "        from . import summary_contract as reader\n        return reader._condition_names(cs)\n    return normalize()",
    "reader = None\ndef normalize(cs):\n    global reader\n    from . import summary_contract as reader\n"
    "    return reader._condition_names(cs)",
    "from . import summary_contract as _summary\ndef outer(cs):\n    reader = None\n    def normalize():\n"
    "        nonlocal reader\n        reader = _summary\n        return reader._condition_names(cs)\n    return normalize()",
    "from . import summary_contract as _summary\nreader = None\ndef normalize(cs):\n    global reader\n"
    "    reader = _summary\n    return reader._condition_names(cs)",
)


INSPECTIONS: list[str] = []
INSPECTION_HOOKS = (
    "__str__",
    "__repr__",
    "__getattribute__",
    "__eq__",
    "__hash__",
    "args",
    "__class__",
    "failure",
)


def own_private_classes() -> list[type]:
    return [cls for cls in own_exception_classes() if cls is not WeightRangeFailure]


# The getset descriptor `BaseException.args`: reading or writing through it bypasses any `args` a class defines.
BASE_ARGS: Any = BaseException.__dict__["args"]


class ForgeUnsupported(Exception):
    """This module's private exception class cannot be built without running its own code."""


def allocate(cls: type) -> BaseException:
    """An instance of `cls` from the first C-level `__new__` in its MRO, so a Python-level allocator defined by the
    unit (or by this suite) is never run. Works for ValueError-, OSError-, and BaseException-based layouts."""
    for klass in cls.__mro__:
        new = klass.__dict__.get("__new__")
        if new is None or isinstance(new, (staticmethod, classmethod, types.FunctionType)):
            continue
        return new(cls)
    raise ForgeUnsupported(cls.__name__)


# Each documented exception class, with a valid failure name for its documented constructor.
DOCUMENTED_FAILURES: dict[type, str] = {
    WeightRangeFailure: FAILURES[0],
    RangeSummaryFailure: range_summary_contract.FAILURES[1],
    WeightSeriesFailure: derive_weight_series.FAILURES[0],
    SummaryContractFailure: summary_contract.FAILURES[0],
}


def implementation_private(cls: type) -> bool:
    """Whether `cls` is one of this module's private exception classes, or a subclass of one."""
    return any(issubclass(cls, private) for private in own_private_classes())


def set_failure(value: BaseException, name) -> None:
    """Install `name` as the failure attribute, whether it lives in `__dict__`, a slot, or a property. Direct
    process control propagates; any other exception from the attempt, a validating setter's `ValueError` or a
    `BaseExceptionGroup` among them, skips the sub-case."""
    try:
        cast(Any, value).failure = name
    except CONTROL:
        raise
    except BaseException as error:
        raise ForgeUnsupported(
            f"{type(value).__name__} keeps no assignable failure attribute: {type(error).__name__}"
        ) from None


def forge(cls: type, name, failure_attribute: bool = True) -> BaseException:
    """An instance of exactly `cls` carrying `name` in its arguments, decided by what the class is.

    - This module's private classes, and subclasses of them, even of a documented class, are allocated through the
      first C-level `__new__` in their own MRO; their own constructor and allocator never run.
    - A documented class, or a subclass of one, is built only through its documented constructor, with a failure
      name from its own published vocabulary, and never with a payload. The payload is then installed with
      `BaseException.args.__set__`, and, when `failure_attribute` is set, as the failure attribute (a sub-case the
      class cannot support is skipped with its reason).
    - Any other class is built through its constructor.

    The arguments are read back through `BaseException.args.__get__`, never through the class's own `args`.
    """
    if implementation_private(cls):
        try:
            value = allocate(cls)
            BASE_ARGS.__set__(value, (name,))
        except Exception as error:
            raise ForgeUnsupported(f"{cls.__name__}: {type(error).__name__}") from None
    else:
        documented = next((base for base in DOCUMENTED_FAILURES if issubclass(cls, base)), None)
        if documented is not None:
            value = cls(DOCUMENTED_FAILURES[documented])
            BASE_ARGS.__set__(value, (name,))
            if failure_attribute:
                set_failure(value, name)
        else:
            value = cls(name)
    if type(value) is not cls:
        raise ForgeUnsupported(f"{cls.__name__} built a {type(value).__name__}")
    arguments = BASE_ARGS.__get__(value)
    if len(arguments) != 1 or arguments[0] is not name:
        raise ForgeUnsupported(f"{cls.__name__} does not keep its arguments")
    return value


def exact_refusal(cls: type, variant: str) -> BaseException:
    """An exact published dependency refusal, built with a name from its own vocabulary, then malformed only through
    base descriptors or a direct attribute deletion."""
    value = cls(DOCUMENTED_FAILURES[cls])
    if variant == "empty args":
        BASE_ARGS.__set__(value, ())
    elif variant == "no failure attribute":
        # The deletion and its verification share one guard: a getter that raises after the deletion is also an
        # unsupported representation, never a test error.
        try:
            del value.failure
            still = hasattr(value, "failure")
        except CONTROL:
            raise
        except BaseException as error:
            raise ForgeUnsupported(
                f"{cls.__name__} keeps no removable failure attribute: {type(error).__name__}"
            ) from None
        if still:
            raise ForgeUnsupported(
                f"{cls.__name__} still has a failure attribute after its deletion"
            )
    return value


class RecordingPayload:
    """A payload placed in an exact dependency refusal. Any use of it while the operation runs is recorded and
    raises: `__str__`, `__repr__`, `__eq__`, `__hash__`, and any attribute read."""

    def _use(self, hook: str) -> None:
        if ARMED[0]:
            INSPECTIONS.append(f"payload.{hook}")
            raise ValueError(MARKER_TEXT)

    def __str__(self):
        self._use("__str__")
        return MARKER_TEXT

    def __repr__(self):
        self._use("__repr__")
        return MARKER_TEXT

    def __eq__(self, other):
        self._use("__eq__")
        return self is other

    def __hash__(self):
        self._use("__hash__")
        return id(self)

    def __getattribute__(self, name):
        if name != "_use":
            object.__getattribute__(self, "_use")("__getattribute__")
        return object.__getattribute__(self, name)


def inspectable(base: type, hook: str) -> BaseException:
    """An instance of a subclass of `base` whose `hook` records each use while the operation runs, then raises."""

    def record():
        INSPECTIONS.append(f"{base.__name__}.{hook}")
        raise ValueError(MARKER_TEXT)

    def class_of(self):
        if ARMED[0]:
            record()
        return type(self)

    namespace = {"__class__": property(class_of)} if hook == "__class__" else {}
    try:
        subtype = type("Inspectable" + base.__name__, (base,), namespace)
    except Exception as error:
        if implementation_private(base):
            # A private class may decline subclassing; only the recording sub-case is skipped, with its reason.
            raise ForgeUnsupported(
                f"{base.__name__} declines a recording subclass: {type(error).__name__}"
            ) from None
        raise
    value = forge(subtype, MARKER_TEXT)
    if hook == "__getattribute__":

        def guard(self, attribute):
            if ARMED[0]:
                record()
            return BaseException.__getattribute__(self, attribute)

        subtype.__getattribute__ = guard
    elif hook in ("args", "failure"):

        def getter(self):
            if ARMED[0]:
                record()
            if hook == "args":
                return BASE_ARGS.__get__(self)
            return object.__getattribute__(self, "__dict__").get("failure")

        setattr(subtype, hook, property(getter))
    elif hook != "__class__":
        original = getattr(base, hook)

        def method(self, *args):
            if ARMED[0]:
                record()
            return original(self, *args)

        setattr(subtype, hook, method)
    return value


FORGED_NAMES = FAILURES + range_summary_contract.FAILURES + derive_weight_series.FAILURES


class NamedFailure(str):
    """A failure-name lookalike that also carries caller-owned data."""

    marker: str


class CallerBase(BaseException):
    """A non-control BaseException a caller or a dependency might raise."""


class RaisingIterable:
    """A caller iterable that raises at `iter` or at `next`.

    `prepare` builds and checks the exception before the operation runs, so an error while building it can never
    stand in for the refusal under test; `raised` records each object actually raised.
    """

    def __init__(self, factory, stage: str) -> None:
        self.factory, self.stage, self.prepared, self.raised = factory, stage, None, []

    def prepare(self) -> None:
        self.raised = []
        self.prepared = self.factory()
        if not isinstance(self.prepared, BaseException):
            raise TypeError(type(self.prepared).__name__)

    def _raise(self):
        value = self.prepared if self.prepared is not None else self.factory()
        self.raised.append(value)
        raise value

    def __iter__(self):
        if self.stage == "iter":
            self._raise()
        return self

    def __next__(self):
        self._raise()


# ---- Hostile subclasses (R4) ----

ARMED = [False]
HOOK_CALLS: list[tuple[str, str]] = []
RAISED: list[type[BaseException]] = [ValueError]


class ZeroOffset(tzinfo):
    """A caller time zone at UTC's offset that is not `datetime.timezone.utc`."""

    def utcoffset(self, value):
        return timedelta(0)

    def dst(self, value):
        return timedelta(0)

    def tzname(self, value):
        return "UTC"


HOOKS = ("__eq__", "__hash__", "__lt__", "__len__", "__bool__", "__iter__", "__getattribute__")
TZ_HOOKS = HOOKS + ("utcoffset", "dst", "tzname", "fromutc")


def hostile_class(base: type, hook: str) -> type:
    """A subclass of `base` whose `hook` records a call and raises while armed, and otherwise behaves as `base`."""
    original = getattr(base, hook, None)

    def guard(self, *args):
        if ARMED[0]:
            HOOK_CALLS.append((base.__name__, hook))
            raise RAISED[0](MARKER_TEXT)
        if original is None:
            if hook == "__bool__":
                return True
            raise TypeError(hook)
        return original(self, *args)

    methods = {hook: guard}
    if hook == "__eq__":
        methods["__hash__"] = base.__hash__
    return type("Hostile" + base.__name__, (base,), methods)


def hostile_copy(value, hook: str, base: type | None = None):
    """A hostile-subclass copy of `value`, built without running any hook."""
    base = type(value) if base is None else base
    cls = hostile_class(base, hook)
    if dataclasses.is_dataclass(base):
        copy = object.__new__(cls)
        for item in dataclasses.fields(base):
            object.__setattr__(copy, item.name, getattr(value, item.name))
        return copy
    if base is datetime:
        return cls(
            value.year,
            value.month,
            value.day,
            value.hour,
            value.minute,
            value.second,
            value.microsecond,
            tzinfo=value.tzinfo,
        )
    if base is date:
        return cls(value.year, value.month, value.day)
    if base is ZeroOffset:
        return cls()
    return cls(value)


def get_path(value, path):
    for key in path:
        value = value[key] if isinstance(key, int) else getattr(value, key)
    return value


def put_path(value, path, new):
    """`value` with the item at `path` replaced, rebuilding each exact container on the way."""
    if not path:
        return new
    key, rest = path[0], path[1:]
    if isinstance(key, int):
        items = list(value)
        items[key] = put_path(items[key], rest, new)
        return tuple(items)
    return dataclasses.replace(value, **{key: put_path(getattr(value, key), rest, new)})


# Every field R4 lists, as a path from the period or from one day, with the class whose subclass is placed there.
HEADER = ("summary", "header")
# All six Coverage counts, written out independently of summary-contract@1.
COVERAGE_FIELDS = (
    "contributing",
    "unresolved",
    "in_conflict",
    "policy_pending",
    "failed",
    "quarantined",
)
POSITION = HEADER + ("watermark", "positions", 0)
PLACEMENTS = [
    ("period", (), RangePeriod),
    ("period", ("kind",), str),
    ("period", ("first_date",), date),
    ("period", ("last_date",), date),
    ("day", (), RangeDay),
    ("day", ("summary",), HealthSummary),
    ("day", ("publication_conditions",), tuple),
    ("day", ("publication_conditions", 0), str),
    ("day", HEADER, SummaryHeader),
    *(
        ("day", HEADER + (name,), str)
        for name in (
            "contract_version",
            "derivation_version",
            "measure",
            "record_type",
            "processor_version",
            "primary_state",
            "body_sha256",
        )
    ),
    ("day", HEADER + ("local_date",), date),
    ("day", HEADER + ("source_selection_policy",), int),
    ("day", HEADER + ("fallback_timezone_identities",), tuple),
    ("day", HEADER + ("fallback_timezone_identities", 0), str),
    ("day", HEADER + ("evidence_conditions",), tuple),
    ("day", HEADER + ("evidence_conditions", 0), str),
    ("day", HEADER + ("coverage",), Coverage),
    *(("day", HEADER + ("coverage", name), int) for name in COVERAGE_FIELDS),
    ("day", HEADER + ("watermark",), DataWatermark),
    ("day", HEADER + ("watermark", "evidence_set_sha256"), str),
    ("day", HEADER + ("watermark", "positions"), tuple),
    ("day", POSITION, DeliveryPosition),
    ("day", POSITION + ("installation_id",), str),
    ("day", POSITION + ("sequence",), int),
    ("day", POSITION + ("receipt_time",), datetime),
    ("day", POSITION + ("processed_at",), datetime),
    ("day", POSITION + ("receipt_time", "tzinfo"), ZeroOffset),
    ("day", POSITION + ("processed_at", "tzinfo"), ZeroOffset),
    ("day", ("summary", "header_bytes"), bytes),
    ("day", ("summary", "evidence_bytes"), bytes),
    ("day", ("summary", "body_bytes"), bytes),
    ("day", ("summary", "summary_sha256"), str),
]


def hostile_base() -> tuple[RangePeriod, RangeDay]:
    """A valued day whose every listed field is filled, so each can be replaced."""
    fixture = day("grouped", D)
    summary = with_header(
        fixture.summary,
        source_selection_policy=3,
        fallback_timezone_identities=('fallback-timezone:[["policy-utc"],"2025b"]',),
    )
    return WEEK, RangeDay(summary, ["refresh-failed"])


def placed(where: str, path, cls: type, hook: str):
    """The base inputs with a hostile subclass of `cls` at `path`, and the hostile object."""
    period, base_day = hostile_base()
    root = period if where == "period" else base_day
    if path and path[-1] == "tzinfo":
        moment = get_path(root, path[:-1])
        hostile = hostile_copy(None, hook, ZeroOffset)
        new = moment.replace(tzinfo=hostile)
        root = put_path(root, path[:-1], new)
    else:
        hostile = hostile_copy(get_path(root, path), hook, cls)
        root = put_path(root, path, hostile) if path else hostile
    if where == "period":
        return root, [base_day], hostile
    return period, [root], hostile


# ---- Health-data-free failures (R14) ----

CONSTANT_TEXT = {
    V1,
    PV,
    HC,
    COMPOSITION,
    "weight-series",
    "weight",
    "summary-contract@1",
    "none",
    *STATE_NAMES,
    *EVIDENCE_NAMES,
    *PUBLICATION_NAMES,
    *STANDING_NAMES,
    *range_summary_contract.PERIOD_KINDS,
}
MARKER_TEXTS = (
    MARKER_TEXT,
    "7314159",
    "2031-07",
    "2031-08",
    "2031, 7",
    "2031, 8",
    "73141.5926",
    "415926535",
    "831415926",
    MARKER_INSTALLATION,
    "7182818",
)
MARKER_INTS = {
    7314159,
    7_182_818,
    epoch_ns(MARKER_INSTANT),
    epoch_ns(MARKER_LATER),
    *(MARKER_RECORD + k for k in range(16)),
}
MARKER_FLOATS = {float(MARKER_GRAMS), float(MARKER_OTHER_GRAMS)}


def is_marker(value) -> bool:
    """Whether a single value is, or spells, a marker input."""
    if isinstance(value, str):
        return any(text in value for text in MARKER_TEXTS)
    if isinstance(value, (bytes, bytearray)):
        return any(text.encode() in value for text in MARKER_TEXTS)
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return value in MARKER_INTS
    if isinstance(value, float):
        return value in MARKER_FLOATS
    if isinstance(value, date):
        return value.year == 2031
    return False


def referents(value) -> list:
    """The objects `value` holds, for the kinds of holder the walker can open (R14).

    Containers, dict views, dataclasses, objects with a `__dict__` or `__slots__`, exceptions (their arguments,
    context, cause, and traceback), tracebacks and frames (their locals), generators and coroutines (their frame's
    locals), functions (defaults, keyword defaults, and closure cells), cells, bound methods (`__self__` and
    `__func__`), built-in bound methods and method wrappers (`__self__`), `functools.partial`, weak references, and
    built-in iterators whose `__reduce__` names what they iterate. It cannot open itertools iterators, which lost
    `__reduce__` in Python 3.14, or other C-level objects that expose nothing.
    """
    if value is None or isinstance(
        value, (str, bytes, bytearray, int, float, complex, date, type, types.ModuleType)
    ):
        return []
    if isinstance(value, dict):
        return [*value.keys(), *value.values()]
    if isinstance(
        value,
        (
            list,
            tuple,
            set,
            frozenset,
            collections.deque,
            collections.abc.KeysView,
            collections.abc.ValuesView,
            collections.abc.ItemsView,
        ),
    ):
        return list(value)
    if isinstance(value, types.GeneratorType):
        return [value.gi_frame]
    if isinstance(value, types.CoroutineType):
        return [value.cr_frame]
    if isinstance(value, types.AsyncGeneratorType):
        return [value.ag_frame]
    if isinstance(value, types.FrameType):
        return list(value.f_locals.values())
    if isinstance(value, types.TracebackType):
        return [value.tb_frame, value.tb_next]
    if isinstance(value, types.FunctionType):
        return [
            *(value.__defaults__ or ()),
            *(value.__kwdefaults__ or {}).values(),
            *(value.__closure__ or ()),
        ]
    if isinstance(value, types.CellType):
        try:
            return [value.cell_contents]
        except ValueError:
            return []
    if isinstance(value, types.MethodType):
        return [value.__self__, value.__func__]
    if isinstance(value, (types.BuiltinMethodType, types.MethodWrapperType)):
        return [value.__self__]
    if isinstance(value, functools.partial):
        return [value.func, *value.args, *value.keywords.values()]
    if isinstance(value, weakref.ref):
        return [value()]
    out = []
    if isinstance(value, BaseException):
        out += [*value.args, value.__cause__, value.__context__, value.__traceback__]
    if dataclasses.is_dataclass(value):
        out += [getattr(value, item.name) for item in dataclasses.fields(value)]
    if isinstance(value, collections.abc.Iterator):
        try:
            reduced = value.__reduce__()
        except Exception:
            reduced = None
        if isinstance(reduced, tuple):
            out += list(reduced[1:])
    if hasattr(value, "__dict__"):
        out += list(vars(value).values())
    for klass in type(value).__mro__:
        slots = vars(klass).get("__slots__", ())
        for name in (slots,) if isinstance(slots, str) else slots:
            out.append(getattr(value, name, None))
    return out


def held(value, forbidden: set[int], seen: set[int], depth: int = 0) -> bool:
    """Whether `value` is, or holds through the referents above, a forbidden object or a marker value."""
    if id(value) in forbidden or is_marker(value):
        return True
    if depth > 16 or id(value) in seen:
        return False
    seen.add(id(value))
    return any(held(item, forbidden, seen, depth + 1) for item in referents(value))


def input_objects(values) -> set[int]:
    """Identities of the inputs and everything inside them, apart from small numbers and shared constant text."""
    found: list = [values]

    def visit(value) -> None:
        if value is None or type(value) is bool or (type(value) is int and abs(value) <= 256):
            return
        if type(value) is str and value in CONSTANT_TEXT:
            return
        found.append(value)
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            for item in dataclasses.fields(value):
                visit(getattr(value, item.name))
        elif type(value) in (list, tuple, set, frozenset):
            for item in value:
                visit(item)
        elif type(value) is dict:
            for item in (*value.keys(), *value.values()):
                visit(item)
        elif isinstance(value, (types.SimpleNamespace, RaisingIterable)):
            for item in vars(value).values():
                visit(item)

    for value in values:
        visit(value)
    return {id(item) for item in found}


def marker_fixtures() -> list[Fixture]:
    """Valid marker days: a measured day, a withheld day with a group and a tie, and a partial day."""

    def weighing(
        k: int, instant: str, grams: str = MARKER_GRAMS, status: str = "usable"
    ) -> Weighing:
        return Weighing(MARKER_RECORD + k, instant, grams, status)

    specs = [
        DaySpec(
            date(2031, 7, 28), (weighing(0, "2031-07-28T07:15:31.415926535Z"),), MARKER_POSITIONS
        ),
        DaySpec(
            MARKER_DAY,
            (
                weighing(1, MARKER_INSTANT),
                weighing(2, MARKER_INSTANT),
                weighing(3, MARKER_LATER),
                weighing(4, MARKER_LATER, MARKER_OTHER_GRAMS),
            ),
            MARKER_POSITIONS,
        ),
        DaySpec(
            date(2031, 7, 30),
            (
                weighing(5, "2031-07-30T07:15:31.415926535Z"),
                weighing(6, "2031-07-30T08:15:31.415926535Z", status="quarantine"),
            ),
            MARKER_POSITIONS,
        ),
    ]
    return [derived(spec) for spec in specs]


MARKER_PUBLICATIONS = (["refresh-failed"], (), {"conflicted"})


def marker_days(fixtures=None) -> list[RangeDay]:
    return range_days(
        marker_fixtures() if fixtures is None else fixtures, list(MARKER_PUBLICATIONS)
    )


def failure_cases() -> list[tuple[str, str, RangePeriod, object, list]]:
    """Each refusal among marker inputs: (name, failure, period, days, replacements)."""
    fixtures = marker_fixtures()
    good = marker_days(fixtures)
    first, withheld, third = (fixture.summary for fixture in fixtures)
    naive = put_path(good[0], POSITION + ("receipt_time",), datetime(2031, 7, 30, 1))
    noncanonical = some(third.body_bytes).replace(b'"weight_grams":', b'"weight_grams": ')
    unvalued = crafted(
        date(2031, 7, 31), "missing", first_id=MARKER_RECORD + 9, positions=MARKER_POSITIONS
    )
    base = epoch_ns(MARKER_INSTANT)
    measured = crafted(
        date(2031, 7, 31),
        "measured",
        body_json(
            [(base, float(MARKER_GRAMS), (MARKER_RECORD + 10,))],
            [(base + 10**9, (MARKER_RECORD + 11, MARKER_RECORD + 12))],
        ),
        first_id=MARKER_RECORD + 10,
        extra=("contributing",),
        positions=MARKER_POSITIONS,
    )
    return [
        ("naive watermark", INVALID, MARKER_PERIOD, [naive] + good[1:], []),
        ("bare day", INVALID, MARKER_PERIOD, good[1], []),
        ("summary item", INVALID, MARKER_PERIOD, [first] + good[1:], []),
        (
            "date subclass",
            INVALID,
            MARKER_PERIOD,
            [put_path(good[0], HEADER + ("local_date",), hostile_copy(date(2031, 7, 28), "__eq__"))]
            + good[1:],
            [],
        ),
        ("reversed", INVALID, MARKER_PERIOD, good[::-1], []),
        (
            "unknown condition",
            INVALID,
            MARKER_PERIOD,
            [RangeDay(first, [MARKER_TEXT])] + good[1:],
            [],
        ),
        ("outside the period", INVALID, RangePeriod("custom", MARKER_DAY, MARKER_DAY), good, []),
        ("period", INVALID, RangePeriod("custom", date(2031, 8, 2), date(2031, 7, 27)), good, []),
        (
            "derivation",
            UNSUPPORTED,
            MARKER_PERIOD,
            good[:2] + [RangeDay(with_header(third, derivation_version=MARKER_DERIVATION), ())],
            [],
        ),
        (
            "digest",
            INVALID,
            MARKER_PERIOD,
            [RangeDay(with_body(first, third.body_bytes, digest=first.header.body_sha256), ())]
            + good[1:],
            [],
        ),
        (
            "unvalued body",
            INVALID,
            MARKER_PERIOD,
            good + [RangeDay(with_body(unvalued, third.body_bytes), ())],
            [],
        ),
        (
            "noncanonical body",
            INVALID,
            MARKER_PERIOD,
            good[:2] + [RangeDay(with_body(third, noncanonical), ())],
            [],
        ),
        ("measured withheld", INVALID, MARKER_PERIOD, good + [RangeDay(measured, ())], []),
        (
            "range refusal",
            INVALID,
            MARKER_PERIOD,
            good,
            [range_spy(raising(lambda: RangeSummaryFailure("range-input-invalid")))],
        ),
        (
            "range ValueError",
            INVARIANT,
            MARKER_PERIOD,
            good,
            [range_spy(raising(lambda: ValueError(MARKER_TEXT)))],
        ),
        (
            "decoder refusal",
            INVALID,
            MARKER_PERIOD,
            good,
            [
                decoder_spy(
                    raising(lambda: WeightSeriesFailure("weight-series-input-invalid"), at=2)
                )
            ],
        ),
        (
            "decoder None",
            INVARIANT,
            MARKER_PERIOD,
            good,
            [decoder_spy(returning(lambda body: None, at=2))],
        ),
        (
            "decoder ValueError",
            INVARIANT,
            MARKER_PERIOD,
            good,
            [decoder_spy(raising(lambda: ValueError(MARKER_TEXT, withheld), at=3))],
        ),
    ]


# ---- Checks ----


class Checks(unittest.TestCase):
    maxDiff = None

    def assert_result_types(self, result) -> None:
        self.assertIs(type(result), WeightRange)
        self.assertIs(type(result.composition_version), str)
        self.assertEqual(result.composition_version, COMPOSITION)
        self.assertIs(type(result.range_summary), RangeSummary)
        self.assertIs(type(result.days), tuple)
        for entry in result.days:
            self.assertIs(type(entry), WeightDay)
            self.assertIs(type(entry.local_date), date)
            self.assertIs(type(entry.primary_state), str)
            for name in ("evidence_conditions", "publication_conditions"):
                self.assertIs(type(getattr(entry, name)), tuple)
                self.assertTrue(all(type(item) is str for item in getattr(entry, name)))
            if entry.point is not None:
                self.assertIs(type(entry.point), WeightPoint)
                self.assertIs(type(some(entry.point).instant_ns), int)
                self.assertIs(type(some(entry.point).weight_grams), float)
                self.assertIs(type(some(entry.point).record_ids), tuple)
                self.assertTrue(all(type(n) is int for n in some(entry.point).record_ids))
        if result.latest is not None:
            self.assertIs(type(result.latest), WeightDay)
            self.assertIn(result.latest, result.days)

    def composed(self, period: RangePeriod, fixtures, publications=None, given=None) -> WeightRange:
        """Compose the fixtures' days and compare the whole result with the model."""
        days = range_days(fixtures, publications) if given is None else given
        result = compose(period, days)
        self.assert_result_types(result)
        expected = expected_range(period, fixtures, publications)
        self.assertEqual(result.days, expected.days)
        self.assertEqual(result.latest, expected.latest)
        self.assertEqual(result.range_summary, expected.range_summary)
        self.assertEqual(result, expected)
        for entry, model in zip(result.days, expected.days, strict=True):
            if model.point is not None:
                self.assertEqual(
                    bits(some(entry.point).weight_grams), bits(some(model.point).weight_grams)
                )
        return result

    def captured(self, period, days, replacements=(), armed: bool = False) -> WeightRangeFailure:
        # assertRaises clears the traceback, so the failure is caught by hand while its traceback is attached.
        # Every injected exception is built and checked before the operation runs. A private class this suite
        # cannot build without running the unit's own code skips the sub-case, visibly.
        try:
            for _, _, stand_in in replacements:
                stand_in.prepare()
            if isinstance(days, RaisingIterable):
                days.prepare()
        except ForgeUnsupported as reason:
            self.skipTest(
                f"cannot build this module's private exception without its own code: {reason}"
            )
        with contextlib.ExitStack() as stack:
            for module, name, stand_in in replacements:
                stack.enter_context(replaced(module, name, stand_in))
            try:
                # Hostile hooks record calls only while the operation runs, never while this suite inspects.
                ARMED[0] = armed
                try:
                    compose(period, days)
                finally:
                    ARMED[0] = False
            except Exception as failure:
                self.assertIs(type(failure), WeightRangeFailure, repr(failure))
                # The refusal under test is the one injected: the very object built, raised once.
                for _, _, stand_in in replacements:
                    if stand_in.prepared is not None:
                        self.assertEqual(len(stand_in.raised), 1)
                        self.assertIs(stand_in.raised[0], stand_in.prepared)
                if isinstance(days, RaisingIterable):
                    self.assertEqual(len(days.raised), 1)
                    self.assertIs(days.raised[0], days.prepared)
                return cast(WeightRangeFailure, failure)
        self.fail("compose_weight_range did not raise WeightRangeFailure")

    def check_failure(self, failure: BaseException, expected: str, inputs, extra=()) -> None:
        self.assertIs(type(failure), WeightRangeFailure, repr(failure))
        self.assertEqual(failure.args, (expected,))
        refusal = cast(WeightRangeFailure, failure)
        self.assertIs(refusal.failure, FAILURES[FAILURES.index(expected)])
        self.assertIs(refusal.args[0], refusal.failure)
        self.assertEqual(vars(failure), {"failure": expected})
        self.assertIsNone(failure.__cause__)
        self.assertIsNone(failure.__context__)
        for text in (
            str(failure),
            repr(failure),
            repr(failure.args),
            repr(vars(failure)),
            "".join(traceback.format_exception(failure)),
        ):
            self.assert_marker_free(text)
        # The caller's own frames hold its input; every frame after them belongs to the call.
        tb = failure.__traceback__
        while tb is not None and tb.tb_frame.f_code.co_filename == __file__:
            tb = tb.tb_next
        if tb is None:
            return
        rendered = "".join(
            traceback.TracebackException(type(failure), failure, tb, capture_locals=True).format()
        )
        self.assert_marker_free(rendered)
        forbidden = input_objects(list(inputs)) | {id(item) for item in extra}
        while tb is not None:
            for name, value in tb.tb_frame.f_locals.items():
                self.assertFalse(
                    held(value, forbidden, set()), f"{tb.tb_frame.f_code.co_name}: {name}"
                )
            tb = tb.tb_next

    def refused(
        self, expected: str, period, days, replacements=(), extra=(), armed: bool = False
    ) -> WeightRangeFailure:
        failure = self.captured(period, days, replacements, armed)
        extra = [
            *extra,
            *(item for _, _, spy in replacements for item in spy.raised),
            *(days.raised if isinstance(days, RaisingIterable) else ()),
        ]
        self.check_failure(failure, expected, [period, days], extra)
        return failure

    def assert_marker_free(self, text: str) -> None:
        for marker in MARKER_TEXTS:
            self.assertNotIn(marker, text)

    def refused_before_range(self, expected: str, period, days, armed: bool = False) -> None:
        """Refused in phase 1: summarize_range is never called."""
        spy = range_spy()
        self.refused(expected, period, days, [spy], armed=armed)
        self.assertEqual(spy[2].calls, [])

    def in_contexts(self, check) -> None:
        """Run `check` normally, while handling a ValueError and a JSONDecodeError holding a marker, inside a
        generator's `throw`, and inside a context manager's `__exit__`."""
        with self.subTest(caller="none"):
            check()
        with self.subTest(caller="handling ValueError"):
            try:
                raise ValueError(MARKER_TEXT, MARKER_GRAMS, marker_days())
            except ValueError:
                check()
        with self.subTest(caller="handling JSONDecodeError"):
            try:
                json.loads(
                    '{"origin": "' + MARKER_TEXT + '", "weight_grams": ' + MARKER_GRAMS + ",}"
                )
            except json.JSONDecodeError:
                check()
        with self.subTest(caller="generator throw"):

            def suspended():
                try:
                    yield
                except ValueError:
                    check()

            generator = suspended()
            next(generator)
            with self.assertRaises(StopIteration):
                generator.throw(ValueError(MARKER_TEXT))
        with self.subTest(caller="context manager exit"):

            class ExitCheck:
                def __enter__(self):
                    return self

                def __exit__(self, *exception):
                    check()
                    return True

            with ExitCheck():
                raise ValueError(MARKER_TEXT)


# ---- R1 ----


class R1GovernedScopeContract(unittest.TestCase):
    def test_contract_shape_and_dependencies(self) -> None:
        self.assertEqual(
            (CONTRACT["contract_schema"], CONTRACT["scope"], CONTRACT["version"], CONTRACT["kind"]),
            (1, "compose-weight-range", "1", "leaf"),
        )
        self.assertEqual(
            CONTRACT["dependencies"],
            [
                {"scope": "range-summary-contract", "version": "1"},
                {"scope": "derive-weight-series", "version": "1"},
                {"scope": "summary-contract", "version": "1"},
            ],
        )
        self.assertEqual(
            [(item["name"], item["outcome"]) for item in CONTRACT["named_failures"]],
            [
                ("weight-range-input-invalid", "invariant-refusal"),
                ("weight-range-derivation-unsupported", "refusal"),
                ("weight-range-invariant-violated", "invariant-refusal"),
            ],
        )
        self.assertEqual(
            [item["name"] for item in CONTRACT["inputs"]],
            ["range_period", "daily_weight_summaries", "publication_conditions"],
        )
        self.assertEqual({item["mode"] for item in CONTRACT["inputs"]}, {"pure"})
        self.assertEqual(
            [item["name"] for item in CONTRACT["outputs"]], ["weight_range", "weight_range_failure"]
        )
        self.assertEqual(CONTRACT["observable_effects"], [])
        oracle = CONTRACT["acceptance_oracle"]
        self.assertEqual(oracle["specification"], "packs/compose-weight-range-1.spec.md")
        self.assertEqual(
            oracle["executable_tests"],
            {"python": "tests/acceptance/test_compose_weight_range_1.py"},
        )
        self.assertEqual(oracle["runner"], "tests/acceptance/run_compose_weight_range_1.sh")
        self.assertEqual(oracle["languages"], ["python"])

    def test_effects_declaration_is_empty(self) -> None:
        self.assertEqual(EFFECTS, {"effects_format": 1, "effects": []})

    def test_scope_map_row_does_not_contradict_contract(self) -> None:
        row = next(
            line for line in SCOPE_MAP.splitlines() if line.startswith("| `compose-weight-range` |")
        )
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        self.assertEqual(cells[1], "leaf")
        self.assertEqual(
            set(re.findall(r"`([a-z0-9-]+)`", cells[-1])),
            {item["scope"] for item in CONTRACT["dependencies"]},
        )
        # Decisions 1-3, as the row now reads.
        self.assertIn("One entry per given day", cells[4])
        self.assertIn("latest point or none", cells[4])
        self.assertIn("tied last instant", cells[4])
        self.assertIn("last plotted day", cells[4])
        self.assertIn("no average, interpolation, trend, BMI, or change judgment", cells[4])


# ---- R2 ----


class R2PureAndDeterministic(Checks):
    def test_same_input_gives_equal_results(self) -> None:
        week = week_fixtures()
        publications = [
            ["refresh-failed"],
            (),
            {"conflicted", "superseded"},
            frozenset(),
            [],
            ("superseded",),
            [],
        ]
        first = self.composed(WEEK, week, publications)
        days = range_days(week, publications)
        for _ in range(3):
            self.assertEqual(compose(WEEK, days), first)
        copies = [
            dataclasses.replace(item, summary=dataclasses.replace(item.summary)) for item in days
        ]
        self.assertEqual(compose(WEEK, copies), first)
        for period in generated_periods()[:3]:
            fixtures, given = generated_range(period, 99)
            expected = self.composed(period, fixtures, given)
            self.assertEqual(compose(period, range_days(fixtures, given)), expected)
            self.assertEqual(compose(period, iter(range_days(fixtures, given))), expected)

    def test_result_ignores_host_timezone_locale_and_hash_seed(self) -> None:
        expected = scenario_text(scenario_inputs())
        self.assertGreaterEqual(expected.count("weight-range-"), 8)
        code = "import test_compose_weight_range_1 as t; print(t.scenario_text())"
        for settings in (
            {"TZ": "America/Los_Angeles", "LC_ALL": "C", "LANG": "C", "PYTHONHASHSEED": "1"},
            {
                "TZ": "Asia/Kolkata",
                "LC_ALL": "en_US.UTF-8",
                "LANG": "en_US.UTF-8",
                "PYTHONHASHSEED": "2",
            },
            {
                "TZ": "Pacific/Chatham",
                "LC_ALL": "de_DE.UTF-8",
                "LANG": "de_DE.UTF-8",
                "PYTHONHASHSEED": "3",
            },
        ):
            with self.subTest(**settings):
                stdout, _ = run_python(code, settings)
                self.assertEqual(stdout.strip().splitlines()[-1], expected)

    def test_operation_reads_no_clock_or_io(self) -> None:
        scenario_text()
        code = r"""
import json, os, sys, time, logging, zoneinfo
# Modules an implementation commonly needs are imported first, and the published modules this unit uses.
import hashlib, re, decimal, fractions, dataclasses, typing, collections, functools, itertools, math, unicodedata
import copy, enum, struct, base64, datetime, string, operator, bisect, heapq, io, traceback, types, inspect
import contextlib, pathlib, sqlite3, shutil, importlib.resources, collections.abc, numbers, codecs, unittest
import locale, calendar, _strptime, json.decoder, json.encoder, binascii, textwrap, weakref, array, ipaddress
import random, signal, subprocess, statistics, tzdata, ast
import activity_tracker_portal.summary_contract
import activity_tracker_portal.range_summary_contract
import activity_tracker_portal.derive_weight_series
import activity_tracker_portal.duplicate_observation_contract
import activity_tracker_portal.interpret_weight
import activity_tracker_portal.interpret_source_projection
# During the calls, the only file-system activity allowed is the import system loading a module: an implementation
# may import any standard-library or published module lazily. An open, metadata read, or listing is allowed only while
# the import system is importing a module; anything else is flagged, on every call, with no warm-up and no path
# exemption.
# A module is being imported only when the import system's own import routine is on the stack. Loader helper methods
# such as FileLoader.get_data, reached through pkgutil.get_data or importlib.resources, are not imports.
def loading():
    frame = sys._getframe(1)
    while frame is not None:
        code = frame.f_code
        if code.co_filename == "<frozen importlib._bootstrap>" and code.co_name in ("_find_and_load", "_load"):
            return True
        frame = frame.f_back
    return False
busy = [False]
def real(path):
    # realpath itself calls os.lstat, so the guards below pass through while it runs.
    busy[0] = True
    try:
        return os.path.realpath(path)
    finally:
        busy[0] = False
host = [os.path.realpath(p) for p in zoneinfo.TZPATH] + [os.path.realpath("/etc/localtime"), "/etc/localtime"]
events = []
phase = ["import"]
WRITE = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
def hook(event, args):
    if phase[0] == "done" or busy[0]:
        return
    if event == "open":
        path, mode, flags = args
        shown = os.fsdecode(path) if isinstance(path, (str, bytes)) else repr(path)
        if phase[0] == "calls" and not loading():
            events.append(["open", shown])
        if isinstance(path, (str, bytes)):
            if ((mode and any(c in mode for c in "wax+")) or (flags or 0) & WRITE) \
                    and not (loading() and ".pyc." in os.path.basename(shown) + "."):
                # The import system may write a module's bytecode cache; nothing else may write.
                events.append(["write", shown])
            resolved = real(shown)
            if any(resolved == h or resolved.startswith(h.rstrip("/") + "/") for h in host):
                events.append(["host-timezone", shown])
    elif event.split(".")[0] in ("socket", "sqlite3", "subprocess", "ctypes", "webbrowser", "urllib", "http") or event in (
            "os.system", "os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.chmod", "os.utime", "os.truncate",
            "os.symlink", "os.link", "os.posix_spawn", "os.exec", "os.fork", "shutil.copyfile", "shutil.rmtree"):
        events.append([event])
    elif phase[0] == "calls" and event in ("os.listdir", "os.scandir", "glob.glob", "os.chdir", "io.open_code") \
            and not loading():
        events.append([event])
def metadata(original, name):
    # CPython raises no audit event for stat-family calls, so they are guarded directly.
    def guard(target, *args, **kwargs):
        if phase[0] == "calls" and not busy[0] and not loading():
            events.append([name, os.fsdecode(target) if isinstance(target, (str, bytes, os.PathLike)) else repr(target)])
        return original(target, *args, **kwargs)
    return guard
for name in ("stat", "lstat", "fstat", "access"):
    setattr(os, name, metadata(getattr(os, name), "os." + name))
# Each clock guard records the read before it raises, so a failure boundary that turns every exception into the
# named refusal cannot hide a clock read on a refusal path.
clocks = []
def forbidden(name):
    def guard(*args, **kwargs):
        if phase[0] != "done":
            clocks.append(name)
        raise AssertionError("clock read")
    return guard
def explicit(original, index, name):
    def guard(*args):
        if len(args) <= index or args[index] is None:
            if phase[0] != "done":
                clocks.append(name)
            raise AssertionError("clock read")
        return original(*args)
    return guard
environment_reads = []
class Environ(collections.abc.MutableMapping):
    def __init__(self, inner):
        self.inner, self.reads = inner, environment_reads
    def note(self, key):
        # Reads are recorded only while the operation runs. A module's own top-level code may read the environment
        # while it is being imported, even lazily during the calls.
        if phase[0] == "calls" and not loading():
            self.reads.append(str(key)[:40])
    def __getitem__(self, key):
        self.note(key); return self.inner[key]
    def __setitem__(self, key, value):
        self.note(key); self.inner[key] = value
    def __delitem__(self, key):
        self.note(key); del self.inner[key]
    def __iter__(self):
        self.note("*"); return iter(self.inner)
    def __len__(self):
        self.note("*"); return len(self.inner)
    def __contains__(self, key):
        self.note(key); return key in self.inner
    # Whole-mapping reads are recorded too, so a copy, a view, a comparison, dict(...), or {**m} cannot escape.
    def get(self, key, default=None):
        self.note(key); return self.inner.get(key, default)
    def copy(self):
        self.note("*"); return self.inner.copy()
    def keys(self):
        self.note("*"); return self.inner.keys()
    def values(self):
        self.note("*"); return self.inner.values()
    def items(self):
        self.note("*"); return self.inner.items()
    def __eq__(self, other):
        self.note("*"); return self.inner == other
    def __ne__(self, other):
        self.note("*"); return self.inner != other
    def __repr__(self):
        self.note("*"); return repr(self.inner)
    __hash__ = None
records = []
class Handler(logging.Handler):
    def emit(self, record):
        records.append(record.name)
logging.getLogger().addHandler(Handler())
logging.getLogger().setLevel(logging.DEBUG)
sys.addaudithook(hook)
for name in ("time", "time_ns", "monotonic", "monotonic_ns", "perf_counter", "perf_counter_ns", "process_time",
             "process_time_ns", "thread_time", "thread_time_ns", "clock_gettime", "clock_gettime_ns",
             "localtime", "ctime", "mktime"):
    if hasattr(time, name):
        setattr(time, name, forbidden("time." + name))
time.gmtime = explicit(time.gmtime, 0, "time.gmtime")
time.asctime = explicit(time.asctime, 0, "time.asctime")
time.strftime = explicit(time.strftime, 1, "time.strftime")
# Both the text mapping and, where the platform has one, the bytes mapping are guarded, so os.getenv and
# os.getenvb are covered too. The guards are installed before the unit is first imported, so a mapping it binds at
# import, such as `from os import environb`, is the guarded one.
original = os.environ
os.environ = Environ(original)
original_bytes = os.environb if os.supports_bytes_environ else None
if original_bytes is not None:
    os.environb = Environ(original_bytes)
assert "activity_tracker_portal.compose_weight_range" not in sys.modules
import activity_tracker_portal.compose_weight_range as module
import test_compose_weight_range_1 as t
# The daily summaries are derived by the published units before the calls begin.
inputs = t.scenario_inputs()
phase[0] = "calls"
first = t.scenario_text(inputs)
second = t.scenario_text(inputs)
phase[0] = "done"
os.environ = original
if original_bytes is not None:
    os.environb = original_bytes
print(json.dumps({"events": events, "clock": clocks, "environment": environment_reads, "logs": records,
                  "same": first == second, "refusals": [first.count("weight-range-"), second.count("weight-range-")]}))
"""
        stdout, stderr = run_python(code, {"TZ": "Europe/London"})
        self.assertEqual(stderr, "")
        self.assertEqual(len(stdout.strip().splitlines()), 1, stdout)
        report = json.loads(stdout)
        # Both runs took every refusal path: one phase-1 fault of each kind, a range fault, an unsupported
        # derivation, and each body fault.
        self.assertEqual(report.pop("refusals"), [8, 8])
        self.assertEqual(
            report, {"events": [], "clock": [], "environment": [], "logs": [], "same": True}
        )

    def test_input_is_not_mutated(self) -> None:
        week = week_fixtures()
        publications = [
            ["superseded", "conflicted", "superseded"],
            [],
            {"refresh-failed"},
            (),
            frozenset(),
            [],
            [],
        ]
        days = range_days(week, publications)
        given = list(days)
        before = [
            (
                id(item),
                id(item.summary),
                id(item.publication_conditions),
                repr(item.publication_conditions),
                item.summary.header_bytes,
                item.summary.evidence_bytes,
                item.summary.body_bytes,
                item.summary.summary_sha256,
                render(item.summary.header),
            )
            for item in given
        ]
        self.composed(WEEK, week, publications, given=given)
        self.assertEqual([id(item) for item in given], [id(item) for item in days])
        self.assertEqual(
            [
                (
                    id(item),
                    id(item.summary),
                    id(item.publication_conditions),
                    repr(item.publication_conditions),
                    item.summary.header_bytes,
                    item.summary.evidence_bytes,
                    item.summary.body_bytes,
                    item.summary.summary_sha256,
                    render(item.summary.header),
                )
                for item in given
            ],
            before,
        )
        self.assertEqual(publications[0], ["superseded", "conflicted", "superseded"])

    def test_values_are_frozen(self) -> None:
        point = WeightPoint(1, 72500.5, (1,))
        entry = WeightDay(D, "measured", ("duplicate-grouped",), ("refresh-failed",), point)
        summary = summarize_range(
            measure="weight-series", record_type="weight", period=WEEK, days=()
        )
        result = WeightRange(COMPOSITION, summary, (entry,), entry)
        expected_fields: dict[type, list[str]] = {
            WeightDay: [
                "local_date",
                "primary_state",
                "evidence_conditions",
                "publication_conditions",
                "point",
            ],
            WeightRange: ["composition_version", "range_summary", "days", "latest"],
        }
        for value in (entry, result):
            with self.subTest(type(value).__name__):
                self.assertTrue(dataclasses.is_dataclass(value))
                self.assertTrue(type(value).__dataclass_params__.frozen)
                names = [item.name for item in dataclasses.fields(value)]
                self.assertEqual(names, expected_fields[type(value)])
                for name in names:
                    with self.assertRaises(dataclasses.FrozenInstanceError):
                        setattr(value, name, None)
        self.assertTrue(issubclass(WeightRangeFailure, Exception))
        failure = WeightRangeFailure(INVALID)
        self.assertEqual(
            (failure.args, failure.failure, vars(failure)),
            ((INVALID,), INVALID, {"failure": INVALID}),
        )


# ---- R3 ----


class R3Constants(unittest.TestCase):
    def test_constants_are_exact(self) -> None:
        self.assertEqual(COMPOSITION_VERSION, "compose-weight-range@1")
        self.assertEqual(MEASURE, "weight-series")
        self.assertEqual(RECORD_TYPE, "weight")
        self.assertEqual(SUPPORTED_DERIVATION_VERSIONS, ("derive-weight-series@1",))
        self.assertEqual(
            FAILURES,
            (
                "weight-range-input-invalid",
                "weight-range-derivation-unsupported",
                "weight-range-invariant-violated",
            ),
        )
        for value in (
            COMPOSITION_VERSION,
            MEASURE,
            RECORD_TYPE,
            *SUPPORTED_DERIVATION_VERSIONS,
            *FAILURES,
        ):
            self.assertIs(type(value), str)
        self.assertIs(type(SUPPORTED_DERIVATION_VERSIONS), tuple)
        self.assertIs(type(FAILURES), tuple)

    def test_constants_match_published_units(self) -> None:
        self.assertIs(MEASURE, derive_weight_series.MEASURE)
        self.assertIs(RECORD_TYPE, derive_weight_series.RECORD_TYPE)
        self.assertIn(RECORD_TYPE, summary_contract.MEASURES[MEASURE])
        self.assertEqual(SUPPORTED_DERIVATION_VERSIONS, (derive_weight_series.DERIVATION_VERSION,))
        self.assertIs(type(SUPPORTED_DERIVATION_VERSIONS), tuple)
        self.assertIs(type(SUPPORTED_DERIVATION_VERSIONS[0]), str)
        # The Interface: it imports these three published modules from the package, and nothing else from it. A
        # relative or an absolute spelling of the same import names the same module.
        modules, findings, deferred = static_access(MODULE_SOURCE)
        if deferred:
            print(
                f"\ncompose_weight_range: bindings left to implementation review: {deferred}",
                file=sys.stderr,
            )
        self.assertEqual(modules, set(DEPENDENCY_MODULES))
        # It uses no private name of any package module, by any static spelling.
        self.assertEqual(findings, [])
        for source in PRIVATE_CONTROLS:
            with self.subTest(refused=source):
                self.assertNotEqual(static_access(source)[1], [])
        for source in PUBLIC_CONTROLS:
            with self.subTest(allowed=source):
                self.assertEqual(static_access(source)[1], [])
        for source in DEFERRED_CONTROLS:
            with self.subTest(deferred=source):
                self.assertEqual(static_access(source)[1], [])
                self.assertNotEqual(static_access(source)[2], [])
        for source, expected_modules in MODULE_CONTROLS:
            with self.subTest(modules=source):
                self.assertEqual(static_access(source)[0], expected_modules)
        # Every binding form Python 3.14 has makes a module alias uncertain, so nothing is said about it.
        for form in BINDING_FORMS:
            with self.subTest(binding=form):
                source = f"from . import summary_contract as _reader\n{form}\n_reader._encode"
                self.assertEqual(static_access(source)[1], [])
                self.assertIn("uncertain name _reader", static_access(source)[2])
        self.assertEqual(static_access(PUBLIC_CONTROLS[0])[0], {"summary_contract"})
        # The call: keyword-only, both arguments required, no others. Python refuses a wrong call with TypeError
        # before the operation runs, so it is never a unit failure.
        parameters = inspect.signature(compose_weight_range).parameters
        self.assertEqual(list(parameters), ["period", "days"])
        for parameter in parameters.values():
            self.assertIs(parameter.kind, inspect.Parameter.KEYWORD_ONLY)
            self.assertIs(parameter.default, inspect.Parameter.empty)
        for args, kwargs in (
            ((WEEK, ()), {}),
            ((WEEK,), {"days": ()}),
            ((), {"period": WEEK}),
            ((), {"days": ()}),
            ((), {"period": WEEK, "days": (), "today": D}),
        ):
            with self.subTest(args=len(args), kwargs=sorted(kwargs)):
                with self.assertRaises(TypeError) as caught:
                    cast(Any, compose_weight_range)(*args, **kwargs)  # a deliberately wrong call
                self.assertIs(type(caught.exception), TypeError)


# ---- R4 ----


class R4AcceptedInputs(Checks):
    def setUp(self) -> None:
        ARMED[0] = False
        HOOK_CALLS.clear()
        RAISED[0] = ValueError

    def tearDown(self) -> None:
        RAISED[0] = ValueError

    def test_days_may_be_any_other_iterable_read_once(self) -> None:
        week = week_fixtures()
        days = range_days(week)
        expected = expected_range(WEEK, week)

        class Once:
            def __init__(self, items):
                self.items, self.iters, self.nexts = items, 0, 0

            def __iter__(self):
                self.iters += 1
                outer = self

                class Iterator:
                    def __init__(self):
                        self.inner = iter(outer.items)

                    def __iter__(self):
                        return self

                    def __next__(self):
                        outer.nexts += 1
                        return next(self.inner)

                return Iterator()

        generator = (item for item in days)
        for name, given in (
            ("list", days),
            ("tuple", tuple(days)),
            ("iterator", iter(days)),
            ("generator", generator),
            ("deque", collections.deque(days)),
            ("map", map(lambda item: item, days)),
            ("chain", itertools.chain(days[:3], days[3:])),
            ("values", dict(enumerate(days)).values()),
            ("reversed", reversed(days[::-1])),
        ):
            with self.subTest(name):
                self.assertEqual(self.composed(WEEK, week, given=given), expected)
        self.assertEqual(list(generator), [])
        once = Once(days)
        self.assertEqual(self.composed(WEEK, week, given=once), expected)
        self.assertEqual((once.iters, once.nexts), (1, len(days) + 1))
        for given in ([], (), iter(()), (item for item in ())):
            result = self.composed(WEEK, [], given=given)
            self.assertEqual((result.days, result.latest), ((), None))
            self.assertEqual(result.range_summary.absent_dates, tuple(period_dates(WEEK)))

    def test_days_that_are_not_a_list_of_days_are_refused(self) -> None:
        week = week_fixtures()
        days = range_days(week)

        def recording(base: type, *args):
            calls = []

            def hook(name):
                def guard(self, *a):
                    if ARMED[0]:
                        calls.append(name)
                    return getattr(base, name)(self, *a)

                return guard

            names = [
                name
                for name in ("__iter__", "__len__", "__getitem__", "__contains__", "__bool__")
                if hasattr(base, name)
            ]
            cls = type("Recording" + base.__name__, (base,), {name: hook(name) for name in names})
            return cls(*args), calls

        class Lookup(collections.abc.Mapping):
            def __init__(self, items):
                self.entries = dict(items)

            def __getitem__(self, key):
                return self.entries[key]

            def __iter__(self):
                return iter(self.entries)

            def __len__(self):
                return len(self.entries)

        day_iterations = []

        class IterableDay(RangeDay):
            """A RangeDay that is also iterable: it is still a bare day, refused before it is read."""

            def __iter__(self):
                if ARMED[0]:
                    day_iterations.append("iter")
                return iter([self])

        cases = [
            ("empty text", ""),
            ("text", "2026-01-15"),
            ("empty bytes", b""),
            ("bytes", b"day"),
            ("bytearray", bytearray(b"day")),
            ("empty dict", {}),
            ("dict", {D: days[3]}),
            ("dict of days", dict.fromkeys(days)),
            ("ordered dict", collections.OrderedDict()),
            ("counter", collections.Counter()),
            ("mapping proxy", types.MappingProxyType({D: days[3]})),
            ("mapping", Lookup({D: days[3]})),
            ("empty mapping", Lookup({})),
            ("none", None),
            ("bare day", days[0]),
            ("iterable day", IterableDay(days[0].summary, ())),
            ("not iterable", 7),
            ("object", object()),
        ]
        recorded = []
        for base, args in (
            (str, ("abc",)),
            (bytes, (b"abc",)),
            (bytearray, (b"abc",)),
            (dict, ({D: days[3]},)),
            (collections.OrderedDict, ({D: days[3]},)),
            (Lookup, ({D: days[3]},)),
        ):
            value, calls = recording(base, *args)
            cases.append((f"{base.__name__} subclass", value))
            recorded.append(calls)
        for name, given in cases:
            with self.subTest(name):
                self.refused_before_range(INVALID, WEEK, given, armed=True)
        self.assertEqual([calls for calls in recorded if calls], [])
        self.assertEqual(day_iterations, [])

    def test_items_must_be_exact_range_days(self) -> None:
        week = week_fixtures()
        days = range_days(week)
        summary = week[3].summary

        class LooseDay(RangeDay):
            pass

        class LooseSummary(HealthSummary):
            pass

        items = [
            ("summary", summary),
            ("pair", (summary, ())),
            ("list", [summary, ()]),
            ("none", None),
            ("dict", {"summary": summary, "publication_conditions": ()}),
            ("namespace", types.SimpleNamespace(summary=summary, publication_conditions=())),
            ("day subclass", LooseDay(summary, ())),
            ("summary is a day", RangeDay(cast(Any, days[3]), ())),
            ("summary is none", RangeDay(cast(Any, None), ())),
            (
                "summary namespace",
                RangeDay(
                    cast(
                        Any,
                        types.SimpleNamespace(
                            **{
                                f.name: getattr(summary, f.name)
                                for f in dataclasses.fields(summary)
                            }
                        ),
                    ),
                    (),
                ),
            ),
            (
                "summary subclass",
                RangeDay(
                    LooseSummary(*[getattr(summary, f.name) for f in dataclasses.fields(summary)]),
                    (),
                ),
            ),
            (
                "header namespace",
                RangeDay(
                    dataclasses.replace(
                        summary,
                        header=types.SimpleNamespace(
                            **{
                                f.name: getattr(summary.header, f.name)
                                for f in dataclasses.fields(summary.header)
                            }
                        ),
                    ),
                    (),
                ),
            ),
        ]
        for name, item in items:
            for position in (0, 3, 6):
                with self.subTest(name, position=position):
                    self.refused_before_range(
                        INVALID, WEEK, days[:position] + [item] + days[position + 1 :]
                    )

    def test_nested_values_must_be_exact_types(self) -> None:
        period, base = hostile_base()
        moment = datetime(2026, 1, 17, 22, tzinfo=UTC)
        cases = [
            ("period", (), None),
            ("period", (), (WEEK.kind, WEEK.first_date, WEEK.last_date)),
            ("period", ("kind",), None),
            ("period", ("kind",), b"iso-week"),
            ("period", ("kind",), 7),
            ("period", ("first_date",), datetime(2026, 1, 12)),
            ("period", ("first_date",), "2026-01-12"),
            ("period", ("last_date",), datetime(2026, 1, 18, tzinfo=UTC)),
            ("period", ("last_date",), None),
            ("day", ("summary",), None),
            ("day", HEADER, None),
            ("day", HEADER, dataclasses.astuple(base.summary.header)),
            *(
                ("day", HEADER + (name,), value)
                for name in (
                    "contract_version",
                    "derivation_version",
                    "measure",
                    "record_type",
                    "processor_version",
                    "primary_state",
                )
                for value in (None, b"text", 1)
            ),
            ("day", HEADER + ("body_sha256",), sha(b"x").encode()),
            ("day", HEADER + ("body_sha256",), 1),
            ("day", HEADER + ("local_date",), datetime(2026, 1, 15)),
            ("day", HEADER + ("local_date",), "2026-01-15"),
            ("day", HEADER + ("local_date",), None),
            ("day", HEADER + ("source_selection_policy",), True),
            ("day", HEADER + ("source_selection_policy",), 3.0),
            ("day", HEADER + ("source_selection_policy",), "3"),
            ("day", HEADER + ("fallback_timezone_identities",), ["policy"]),
            ("day", HEADER + ("fallback_timezone_identities",), ("policy", 1)),
            ("day", HEADER + ("fallback_timezone_identities",), None),
            ("day", HEADER + ("evidence_conditions",), ["duplicate-grouped"]),
            ("day", HEADER + ("evidence_conditions",), (None,)),
            ("day", HEADER + ("evidence_conditions",), "x"),
            ("day", HEADER + ("coverage",), None),
            ("day", HEADER + ("coverage",), (3, 0, 0, 0, 0, 0)),
            *(
                ("day", HEADER + ("coverage", name), value)
                for name in COVERAGE_FIELDS
                for value in (True, 3.0, "3", None)
            ),
            ("day", HEADER + ("watermark",), None),
            ("day", HEADER + ("watermark",), (POSITIONS, "digest")),
            ("day", HEADER + ("watermark", "evidence_set_sha256"), None),
            ("day", HEADER + ("watermark", "evidence_set_sha256"), b"digest"),
            ("day", HEADER + ("watermark", "positions"), list(POSITIONS)),
            ("day", HEADER + ("watermark", "positions"), (None,)),
            ("day", HEADER + ("watermark", "positions"), (dataclasses.astuple(POSITIONS[0]),)),
            ("day", POSITION + ("installation_id",), b"installation-a"),
            ("day", POSITION + ("installation_id",), None),
            ("day", POSITION + ("sequence",), True),
            ("day", POSITION + ("sequence",), 41.0),
            ("day", POSITION + ("sequence",), "41"),
            ("day", POSITION + ("receipt_time",), moment.date()),
            ("day", POSITION + ("receipt_time",), moment.isoformat()),
            ("day", POSITION + ("processed_at",), None),
            ("day", POSITION + ("processed_at",), moment.timestamp()),
            ("day", ("summary", "header_bytes"), bytearray(base.summary.header_bytes)),
            ("day", ("summary", "header_bytes"), base.summary.header_bytes.decode()),
            ("day", ("summary", "header_bytes"), memoryview(base.summary.header_bytes)),
            ("day", ("summary", "header_bytes"), None),
            ("day", ("summary", "evidence_bytes"), bytearray(base.summary.evidence_bytes)),
            ("day", ("summary", "evidence_bytes"), None),
            ("day", ("summary", "body_bytes"), bytearray(some(base.summary.body_bytes))),
            ("day", ("summary", "body_bytes"), some(base.summary.body_bytes).decode()),
            ("day", ("summary", "summary_sha256"), None),
            ("day", ("summary", "summary_sha256"), b"digest"),
        ]
        for where, path, value in cases:
            with self.subTest(where=where, path=path, value=type(value).__name__):
                if where == "period":
                    given_period, given = (put_path(period, path, value) if path else value), [base]
                else:
                    given_period, given = period, [put_path(base, path, value)]
                self.refused_before_range(INVALID, given_period, given)

    def test_watermark_times_must_be_exactly_utc(self) -> None:
        from zoneinfo import ZoneInfo

        period, base = hostile_base()
        position = get_path(base, POSITION)
        decoded = decode_summary(
            base.summary.header_bytes, base.summary.evidence_bytes, base.summary.body_bytes
        )
        self.assertEqual(
            self.composed(
                period,
                [day("grouped", D)],
                [["refresh-failed"]],
                given=[RangeDay(decoded, ["refresh-failed"])],
            )
            .days[0]
            .point,
            day("grouped", D).point,
        )
        accepted = put_path(
            base,
            POSITION + ("receipt_time",),
            position.receipt_time.replace(tzinfo=timezone(timedelta(0))),
        )
        self.assertEqual(compose(period, [accepted]), compose(period, [base]))
        zones = [
            None,
            timezone(timedelta(0), "UTC"),
            timezone(timedelta(hours=1)),
            timezone(-timedelta(hours=5)),
            ZoneInfo("UTC"),
            ZoneInfo("Etc/UTC"),
            ZoneInfo("Europe/London"),
            ZeroOffset(),
        ]
        for zone in zones:
            for field in ("receipt_time", "processed_at"):
                with self.subTest(zone=repr(zone), field=field):
                    moment = getattr(position, field).replace(tzinfo=zone)
                    self.refused_before_range(
                        INVALID, period, [put_path(base, POSITION + (field,), moment)]
                    )

    def test_subclasses_are_refused_without_running_their_code(self) -> None:
        for raised in (ValueError, CallerBase):
            RAISED[0] = raised
            for where, path, cls in PLACEMENTS:
                for hook in TZ_HOOKS if cls is ZeroOffset else HOOKS:
                    with self.subTest(
                        path=(where,) + tuple(path),
                        cls=cls.__name__,
                        hook=hook,
                        raised=raised.__name__,
                    ):
                        HOOK_CALLS.clear()
                        period, days, hostile = placed(where, path, cls, hook)
                        spy = range_spy()
                        failure = self.captured(period, days, [spy], armed=True)
                        self.assertEqual(HOOK_CALLS, [])
                        self.assertEqual(spy[2].calls, [])
                        self.check_failure(failure, INVALID, [period, days], [hostile])

    def test_publication_conditions_must_be_a_plain_collection(self) -> None:
        week = week_fixtures()
        days = range_days(week)
        valid = [
            ["refresh-failed", "conflicted", "refresh-failed"],
            ("superseded",),
            {"conflicted"},
            frozenset({"reconciliation-failed", "reconciliation-pending"}),
            [],
            (),
            set(),
            frozenset(),
        ]
        for given in valid:
            with self.subTest(type(given).__name__, given=sorted(given)):
                publications = [given] + [()] * 6
                result = self.composed(WEEK, week, publications)
                self.assertEqual(
                    result.days[0].publication_conditions,
                    tuple(name for name in PUBLICATION_NAMES if name in set(given)),
                )
        calls = []

        class Recorded:
            def __iter__(self):
                calls.append("iter")
                return iter(["refresh-failed"])

            def __len__(self):
                calls.append("len")
                return 1

            def __bool__(self):
                calls.append("bool")
                return True

        class PlainList(list):
            pass

        hostile_name = hostile_copy("refresh-failed", "__hash__", str)
        refused = [
            ("generator", (name for name in ["refresh-failed"])),
            ("iterator", iter(["refresh-failed"])),
            ("dict", {"refresh-failed": True}),
            ("keys", {"refresh-failed": True}.keys()),
            ("text", "conflicted"),
            ("empty text", ""),
            ("bytes", b"conflicted"),
            ("bytearray", bytearray()),
            ("none", None),
            ("deque", collections.deque(["refresh-failed"])),
            ("list subclass", PlainList(["refresh-failed"])),
            ("tuple subclass", hostile_copy(("refresh-failed",), "__len__", tuple)),
            ("set subclass", type("Names", (set,), {})({"refresh-failed"})),
            ("frozenset subclass", type("Names", (frozenset,), {})({"refresh-failed"})),
            ("user list", collections.UserList(["refresh-failed"])),
            ("range", range(1)),
            ("recorded", Recorded()),
            ("raising", RaisingIterable(lambda: ValueError(MARKER_TEXT), "iter")),
            ("str subclass item", [hostile_name]),
            ("bytes item", [b"refresh-failed"]),
            ("none item", [None]),
            ("int item", (1,)),
            ("tuple item", [("refresh-failed",)]),
        ]
        for name, given in refused:
            with self.subTest(name):
                self.refused_before_range(
                    INVALID,
                    WEEK,
                    [RangeDay(week[0].summary, cast(Any, given))] + days[1:],
                    armed=True,
                )
        self.assertEqual((calls, HOOK_CALLS), ([], []))
        # Names outside the vocabulary are range-summary-contract@1's to refuse.
        for given in (
            ["source-conflict"],
            ("",),
            {"refresh-failed", "Refresh-Failed"},
            frozenset({MARKER_TEXT}),
        ):
            with self.subTest(name=sorted(given)):
                spy = range_spy()
                self.refused(
                    INVALID, WEEK, [RangeDay(week[0].summary, cast(Any, given))] + days[1:], [spy]
                )
                self.assertEqual(len(spy[2].calls), 1)


# ---- R5 ----


class R5RangeSummaryContract(Checks):
    def test_range_summary_is_summarize_ranges_result(self) -> None:
        week = week_fixtures()
        publications = [
            ["refresh-failed", "refresh-failed"],
            (),
            {"conflicted", "superseded"},
            frozenset(),
            [],
            ("newer-evidence-pending",),
            [],
        ]
        ranges = [
            (WEEK, week, publications),
            (WEEK, [], []),
            (preset_period(30, date(2026, 1, 31)), week[2:5], publications[2:5]),
        ]
        for period, fixtures, given in ranges:
            with self.subTest(period=period.kind, count=len(fixtures)):
                spy = range_spy()
                with replaced(*spy):
                    result = compose(period, range_days(fixtures, given))
                expected = summarize_range(
                    measure="weight-series",
                    record_type="weight",
                    period=period,
                    days=[
                        RangeDay(f.summary, tuple(p)) for f, p in zip(fixtures, given, strict=True)
                    ],
                )
                self.assertEqual(result.range_summary, expected)
                self.assertEqual(len(spy[2].calls), 1)
                kwargs = spy[2].bound[0]
                self.assertEqual(set(kwargs), {"measure", "record_type", "period", "days"})
                self.assertIs(kwargs["measure"], MEASURE)
                self.assertIs(kwargs["record_type"], RECORD_TYPE)
                self.assertIs(type(kwargs["period"]), RangePeriod)
                self.assertEqual(kwargs["period"], period)
                passed = list(kwargs["days"])
                self.assertEqual(len(passed), len(fixtures))
                for item, fixture, names in zip(passed, fixtures, given, strict=True):
                    self.assertIs(type(item), RangeDay)
                    self.assertIs(item.summary, fixture.summary)
                    self.assertIs(type(item.publication_conditions), tuple)
                    self.assertEqual(set(item.publication_conditions), set(names))

        # The result is passed through unchanged: nothing is recounted, and no field is replaced.
        def distinctive(summary: RangeSummary) -> RangeSummary:
            return dataclasses.replace(
                summary,
                coverage=Coverage(101, 102, 103, 104, 105, 106),
                complete=True,
                valued_dates=(),
                absent_dates=(D,),
                primary_state_counts=(("measured", 99),),
                processor_versions=("interpret-weight@9",),
            )

        spy = range_spy(returning(distinctive))
        with replaced(*spy):
            result = compose(WEEK, range_days(week, publications))
        self.assertEqual(
            result.range_summary,
            distinctive(expected_range(WEEK, week, publications).range_summary),
        )
        self.assertEqual(result.days, expected_range(WEEK, week, publications).days)

    def test_range_refusals_are_input_invalid(self) -> None:
        week = week_fixtures()
        days = range_days(week)
        summary = week[3].summary
        cases = [
            ("reversed", WEEK, days[::-1]),
            ("swapped", WEEK, days[:2] + [days[3], days[2]] + days[4:]),
            ("repeated", WEEK, days[:4] + [days[3]] + days[4:]),
            (
                "before the period",
                RangePeriod("custom", date(2026, 1, 13), date(2026, 1, 18)),
                days,
            ),
            ("after the period", RangePeriod("custom", date(2026, 1, 12), date(2026, 1, 17)), days),
            ("reversed period", RangePeriod("custom", date(2026, 1, 18), date(2026, 1, 12)), days),
            (
                "preset length",
                RangePeriod("last-7-dates", date(2026, 1, 12), date(2026, 1, 19)),
                days,
            ),
            ("unknown kind", RangePeriod("weekly", date(2026, 1, 12), date(2026, 1, 18)), days),
            ("too long", RangePeriod("custom", date(2025, 1, 12), date(2026, 1, 18)), days),
            (
                "iso week not on Monday",
                RangePeriod("iso-week", date(2026, 1, 13), date(2026, 1, 18)),
                days[1:],
            ),
            (
                "contract version",
                WEEK,
                days[:3]
                + [RangeDay(with_header(summary, contract_version="summary-contract@2"), ())]
                + days[4:],
            ),
            (
                "condition name",
                WEEK,
                days[:3] + [RangeDay(summary, ["source-conflict"])] + days[4:],
            ),
        ]
        for name, period, given in cases:
            with self.subTest(name):
                spy = range_spy()
                self.refused(INVALID, period, given, [spy])
                self.assertEqual(len(spy[2].calls), 1)
        for name in range_summary_contract.FAILURES:
            with self.subTest(stand_in=name):
                self.refused(
                    INVALID,
                    WEEK,
                    days,
                    [range_spy(raising(lambda name=name: RangeSummaryFailure(name)))],
                )

    def test_other_measure_days_are_refused(self) -> None:
        week = week_fixtures()
        days = range_days(week)
        others = [
            crafted(
                D,
                "measured",
                {"count": 5},
                measure="daily-steps",
                record_type="steps",
                derivation="derive-daily-steps@1",
                processor="interpret-steps@1",
            ),
            crafted(
                D,
                "missing",
                measure="heart-rate-summary",
                record_type="heart-rate",
                derivation="derive-heart-rate-summary@1",
                processor="interpret-heart-rate@1",
            ),
            crafted(
                D,
                "missing",
                measure="sleep-summary",
                record_type="sleep-session",
                derivation="derive-sleep-summary@1",
                processor="interpret-sleep-session@1",
            ),
            # Weight-series headers that name another record type, or a steps body under this derivation version.
            with_header(week[3].summary, record_type="steps"),
            with_header(week[3].summary, measure="daily-steps"),
            crafted(
                D,
                "measured",
                {"count": 5},
                measure="daily-steps",
                record_type="steps",
                derivation=V1,
                processor="interpret-steps@1",
            ),
        ]
        for index, summary in enumerate(others):
            with self.subTest(index):
                spy = range_spy()
                self.refused(INVALID, WEEK, days[:3] + [RangeDay(summary, ())] + days[4:], [spy])
                self.assertEqual(len(spy[2].calls), 1)

    def test_gaps_are_allowed(self) -> None:
        period = preset_period(30, date(2026, 1, 31))
        fixtures = [
            day("measured", date(2026, 1, 2)),
            day("withheld", date(2026, 1, 9)),
            day("missing", date(2026, 1, 20)),
            day("grouped", date(2026, 1, 21)),
        ]
        result = self.composed(period, fixtures, [[], ["refresh-failed"], (), ()])
        self.assertEqual(
            [entry.local_date for entry in result.days], [f.local_date for f in fixtures]
        )
        self.assertEqual(result.range_summary.date_count, 30)
        self.assertEqual(
            result.range_summary.absent_dates,
            tuple(d for d in period_dates(period) if d not in {f.local_date for f in fixtures}),
        )
        self.assertEqual(
            result.range_summary.valued_dates,
            (date(2026, 1, 2), date(2026, 1, 9), date(2026, 1, 21)),
        )
        self.assertEqual(some(result.latest).local_date, date(2026, 1, 21))
        one = self.composed(RangePeriod("custom", date(2026, 1, 20), date(2026, 1, 20)), [])
        self.assertEqual(
            (one.days, one.latest, one.range_summary.absent_dates), ((), None, (date(2026, 1, 20),))
        )


# ---- R6 ----


class R6DerivationVersions(Checks):
    def test_unknown_derivation_version_is_unsupported(self) -> None:
        week = week_fixtures()
        days = range_days(week)
        grouped = week[3].summary
        versions = [
            V2,
            "derive-weight-series@10",
            "derive-weight-series@0",
            "derive-daily-steps@1",
            "derive-weight-series",
            "Derive-Weight-Series@1",
            "derive-weight-series@1 ",
            MARKER_DERIVATION,
        ]
        for version in versions:
            for position in (0, 3, 5):
                with self.subTest(version=version, position=position):
                    fixture = week[position]
                    given = (
                        days[:position]
                        + [RangeDay(with_header(fixture.summary, derivation_version=version), ())]
                        + days[position + 1 :]
                    )
                    decoder = decoder_spy()
                    self.refused(UNSUPPORTED, WEEK, given, [decoder])
                    # Every day's version is checked before any body is decoded.
                    self.assertEqual(decoder[2].calls, [])
        # A whole range built under another version, with the same bodies.
        built = crafted(
            D,
            "measured",
            json.loads(some(grouped.body_bytes)),
            derivation=V2,
            first_id=11,
            extra=("contributing", "contributing"),
        )
        self.refused(UNSUPPORTED, WEEK, [RangeDay(built, ())])

    def test_unsupported_applies_to_days_without_a_value(self) -> None:
        for recipe in (
            "missing",
            "failed",
            "quarantined",
            "policy-pending",
            "unresolved",
            "conflict",
        ):
            for version in (V2, MARKER_DERIVATION):
                with self.subTest(recipe=recipe, version=version):
                    fixture = day(recipe, date(2026, 1, 14))
                    self.assertIn(fixture.state, UNVALUED)
                    given = [
                        RangeDay(day("measured", date(2026, 1, 12)).summary, ()),
                        RangeDay(with_header(fixture.summary, derivation_version=version), ()),
                        RangeDay(day("grouped", D).summary, ()),
                    ]
                    self.refused(UNSUPPORTED, WEEK, given)
        for state in UNVALUED:
            with self.subTest(state=state, built=True):
                self.refused(UNSUPPORTED, WEEK, [RangeDay(crafted(D, state, derivation=V2), ())])

    def test_processor_versions_are_not_checked(self) -> None:
        base = epoch_ns(at(D, "07:15:00"))
        fixtures = [
            crafted_fixture(
                date(2026, 1, 13),
                "measured",
                [(base - 2 * 86400 * 10**9, 72000.5, (3,))],
                processor="interpret-weight@2",
            ),
            crafted_fixture(D, "partial", [(base, 72100.25, (5,))], processor="interpret-steps@1"),
            crafted_fixture(date(2026, 1, 16), "quarantined", processor="interpret-weight@99"),
            day("grouped", date(2026, 1, 17)),
        ]
        result = self.composed(WEEK, fixtures)
        self.assertEqual(
            result.range_summary.processor_versions,
            (
                "interpret-steps@1",
                "interpret-weight@1",
                "interpret-weight@2",
                "interpret-weight@99",
            ),
        )
        self.assertEqual(some(result.latest).local_date, date(2026, 1, 17))

    def test_failure_precedence_is_types_range_derivation_then_body(self) -> None:
        week = week_fixtures()
        days = range_days(week)
        measured, withheld, missing, grouped = (f.summary for f in week[:4])
        v2 = RangeDay(with_header(grouped, derivation_version=V2), ())
        v2_unvalued = RangeDay(with_header(week[6].summary, derivation_version=V2), ())
        naive = put_path(days[0], POSITION + ("receipt_time",), datetime(2026, 1, 17, 22))
        bad_digest = RangeDay(
            with_body(measured, grouped.body_bytes, digest=measured.header.body_sha256), ()
        )
        no_body = RangeDay(with_body(measured, None, digest=measured.header.body_sha256), ())
        unvalued_body = RangeDay(with_body(missing, b"{}"), ())
        broken = RangeDay(with_body(measured, some(measured.body_bytes).replace(b",", b", ")), ())
        measured_withheld_day = RangeDay(measured_withheld(date(2026, 1, 13)), ())
        # 1 before 2: a phase-1 fault with a range fault, or with any later fault, never reaches summarize_range.
        for name, given in (
            ("types and range", [naive] + days[1:][::-1]),
            ("types and derivation", [naive] + days[1:3] + [v2] + days[4:]),
            ("types and body", [naive, unvalued_body] + days[2:]),
        ):
            with self.subTest(name):
                self.refused_before_range(INVALID, WEEK, given)
        # 2 before 3: a range fault with an unsupported day.
        for name, period, given in (
            ("order", WEEK, [days[0], days[2], days[1], v2] + days[4:]),
            (
                "outside",
                RangePeriod("custom", date(2026, 1, 12), date(2026, 1, 14)),
                days[:3] + [v2],
            ),
            (
                "condition",
                WEEK,
                [RangeDay(measured, ["source-conflict"])] + days[1:3] + [v2] + days[4:],
            ),
            (
                "measure",
                WEEK,
                [RangeDay(with_header(measured, measure="daily-steps"), ())]
                + days[1:3]
                + [v2]
                + days[4:],
            ),
        ):
            with self.subTest(name):
                self.refused(INVALID, period, given)
        # A dependency's unexpected failure in step 2 also comes before step 3.
        self.refused(
            INVARIANT,
            WEEK,
            days[:3] + [v2] + days[4:],
            [range_spy(raising(lambda: ValueError(MARKER_TEXT)))],
        )
        # 3 before 4: an unsupported day with each body fault, on a later or an earlier date, or on the same day.
        unsupported_days = [
            v2,
            v2_unvalued,
            RangeDay(with_header(measured, derivation_version=V2), ()),
        ]
        faults = [
            ("digest", bad_digest),
            ("no body", no_body),
            ("unvalued body", unvalued_body),
            ("decoder refusal", broken),
            ("measured withheld", measured_withheld_day),
            (
                "late digest",
                RangeDay(
                    with_body(
                        week[5].summary,
                        grouped.body_bytes,
                        digest=week[5].summary.header.body_sha256,
                    ),
                    (),
                ),
            ),
        ]
        for name, fault in faults:
            for unsupported in unsupported_days:
                if unsupported.summary.header.local_date == fault.summary.header.local_date:
                    continue
                with self.subTest(name, unsupported=str(unsupported.summary.header.local_date)):
                    decoder = decoder_spy()
                    self.refused(UNSUPPORTED, WEEK, on_date(days, fault, unsupported), [decoder])
                    self.assertEqual(decoder[2].calls, [])
        same_day = RangeDay(
            with_header(
                with_body(grouped, measured.body_bytes, digest=grouped.header.body_sha256),
                derivation_version=V2,
            ),
            (),
        )
        self.refused(UNSUPPORTED, WEEK, on_date(days, same_day))


# ---- R7 ----


class R7Bodies(Checks):
    def test_valued_body_must_match_its_digest(self) -> None:
        week = week_fixtures()
        days = range_days(week)
        measured, grouped = week[0].summary, week[3].summary
        faults = [
            (
                "other body",
                with_body(measured, grouped.body_bytes, digest=measured.header.body_sha256),
            ),
            ("other digest", with_header(measured, body_sha256=grouped.header.body_sha256)),
            (
                "upper-case digest",
                with_header(measured, body_sha256=some(measured.header.body_sha256).upper()),
            ),
            ("no digest", with_header(measured, body_sha256=None)),
            ("no body", with_body(measured, None, digest=measured.header.body_sha256)),
            ("no body or digest", with_body(measured, None)),
            (
                "truncated digest",
                with_header(measured, body_sha256=some(measured.header.body_sha256)[:-1]),
            ),
        ]
        for name, summary in faults:
            for state in ("measured", "partial"):
                with self.subTest(name, state=state):
                    summary_in_state = with_header(summary, primary_state=state)
                    decoder = decoder_spy()
                    self.refused(
                        INVALID, WEEK, on_date(days, RangeDay(summary_in_state, ())), [decoder]
                    )
                    # The digest is checked before this day's body is decoded.
                    self.assertFalse(
                        any(given is summary_in_state for given in decoded(decoder[2]))
                    )
        # A body whose digest is right is accepted as given.
        self.composed(WEEK, week)

    def test_day_without_value_must_have_no_body(self) -> None:
        week = week_fixtures()
        days = range_days(week)
        missing, grouped = week[2].summary, week[3].summary
        for state in UNVALUED:
            summary = with_header(missing, primary_state=state)
            for name, faulty in (
                ("body and digest", with_body(summary, grouped.body_bytes)),
                ("body only", with_body(summary, grouped.body_bytes, digest=None)),
                ("digest only", with_body(summary, None, digest=grouped.header.body_sha256)),
                ("empty body", with_body(summary, b"")),
            ):
                with self.subTest(state=state, fault=name):
                    decoder = decoder_spy()
                    self.refused(
                        INVALID, WEEK, days[:2] + [RangeDay(faulty, ())] + days[3:], [decoder]
                    )
                    self.assertFalse(any(given is faulty for given in decoded(decoder[2])))

    def test_bodies_are_read_through_the_derive_decoder(self) -> None:
        week = week_fixtures()
        decoder = decoder_spy()
        with replaced(*decoder):
            result = self.composed(WEEK, week)
        valued = [f.summary for f in week if f.state in VALUED]
        # Once for each valued day, with the summary itself as its only argument, however the call spells it.
        self.assertTrue(all(set(arguments) == {"summary"} for arguments in decoder[2].bound))
        self.assertEqual(
            sorted(map(id, decoded(decoder[2]))), sorted(id(summary) for summary in valued)
        )
        # Each valued day's point is the very latest point the decoder returned.
        returned = {}

        def keep(summary, body):
            returned[id(summary)] = body
            return body

        decoder = decoder_spy(
            lambda spy, args, kwargs: keep(spy.bound[-1]["summary"], spy.original(*args, **kwargs))
        )
        with replaced(*decoder):
            result = compose(WEEK, range_days(week))
        self.assertEqual(set(returned), {id(summary) for summary in valued})
        for entry, fixture in zip(result.days, week, strict=True):
            if fixture.state not in VALUED:
                continue
            body = returned[id(fixture.summary)]
            if body.latest is None:
                self.assertIsNone(entry.point)
            else:
                self.assertIs(entry.point, body.latest)
        # A decoder that gives another valid latest point decides the entry's point: no body is parsed here.
        other = WeightPoint(epoch_ns(at(D, "05:00:00")), 61234.5, (77, 78))

        def substitute(body):
            return WeightSeriesBody(
                other if body.latest is not None else None, body.points, body.ties
            )

        decoder = decoder_spy(lambda spy, args, kwargs: substitute(spy.original(*args, **kwargs)))
        with replaced(*decoder):
            result = compose(WEEK, range_days(week))
        for entry in result.days:
            if entry.point is not None:
                self.assertIs(entry.point, other)
        self.assertEqual(
            sum(1 for entry in result.days if entry.point is not None),
            sum(1 for f in week if f.point is not None),
        )

    def test_malformed_or_noncanonical_body_is_input_invalid(self) -> None:
        week = week_fixtures()
        days = range_days(week)
        measured, grouped = week[0].summary, week[3].summary
        body = json.loads(some(grouped.body_bytes))
        point = body["points"][0]
        bodies = [
            ("spaced", some(grouped.body_bytes).replace(b",", b", ")),
            ("pretty", json.dumps(body, indent=1, sort_keys=True).encode()),
            (
                "unsorted keys",
                json.dumps(
                    {"ties": body["ties"], "points": body["points"], "latest": body["latest"]},
                    separators=(",", ":"),
                ).encode(),
            ),
            ("not json", b'{"latest":'),
            ("empty", b""),
            ("array", b"[]"),
            ("object", b"{}"),
            ("no points", encoded({"latest": None, "points": [], "ties": []})),
            ("reversed points", encoded(dict(body, points=body["points"][::-1]))),
            ("wrong latest", encoded(dict(body, latest=point))),
            ("latest withheld without a tie", encoded(dict(body, latest=None))),
            (
                "short instant",
                encoded(
                    dict(
                        body,
                        points=[dict(p, instant=p["instant"][:19] + "Z") for p in body["points"]],
                        latest=dict(body["latest"], instant=body["latest"]["instant"][:19] + "Z"),
                    )
                ),
            ),
            (
                "integer identity",
                some(grouped.body_bytes).replace(b'"record_ids":["', b'"record_ids":[', 1),
            ),
            ("extra key", encoded(dict(body, mean=72000.5))),
            ("count body", encoded({"count": 5})),
            ("utf-16", some(grouped.body_bytes).decode().encode("utf-16")),
        ]
        for name, data in bodies:
            for target, state in ((grouped, "measured"), (measured, "partial")):
                with self.subTest(name, state=state):
                    faulty = with_header(with_body(target, data), primary_state=state)
                    decoder = decoder_spy()
                    self.refused(INVALID, WEEK, on_date(days, RangeDay(faulty, ())), [decoder])
                    # The digest fits, so the published decoder is what refuses the body.
                    self.assertTrue(any(given is faulty for given in decoded(decoder[2])))

    def test_measured_day_with_withheld_latest_is_input_invalid(self) -> None:
        week = week_fixtures()
        days = range_days(week)
        withheld = week[1]
        self.assertEqual((withheld.state, withheld.point), ("partial", None))
        self.composed(WEEK, week)
        measured_header = with_header(withheld.summary, primary_state="measured")
        for name, summary in (
            ("relabelled", measured_header),
            ("built", measured_withheld(date(2026, 1, 13))),
        ):
            with self.subTest(name):
                self.refused(INVALID, WEEK, [days[0], RangeDay(summary, ())] + days[2:])
        # The same withheld body on a partial day is a day with no point.
        built = crafted_fixture(
            date(2026, 1, 13),
            "partial",
            [(epoch_ns(at(date(2026, 1, 13), "06:00:00")), 72000.5, (1,))],
            [(epoch_ns(at(date(2026, 1, 13), "07:00:00")), (2, 3))],
        )
        self.assertIsNone(built.point)
        self.composed(WEEK, [week[0], built] + week[2:])


# ---- R8 ----


class R8DayEntries(Checks):
    def test_each_given_day_gives_one_entry(self) -> None:
        period = preset_period(30, date(2026, 2, 12))
        fixtures = [
            day(recipe, date(2026, 1, 14) + timedelta(days=index))
            for index, recipe in enumerate(RECIPES)
        ]
        self.assertEqual({f.state for f in fixtures}, set(STATE_NAMES))
        result = self.composed(period, fixtures)
        self.assertEqual(len(result.days), len(fixtures))
        self.assertEqual(
            [entry.local_date for entry in result.days], [f.local_date for f in fixtures]
        )
        self.assertEqual(
            [entry.primary_state for entry in result.days], [f.state for f in fixtures]
        )

    def test_entries_are_ascending_and_absent_dates_have_none(self) -> None:
        period = preset_period(90, date(2026, 3, 31))
        fixtures, publications = generated_range(period, 20_261_201, density=0.4)
        result = self.composed(period, fixtures, publications)
        dates = [entry.local_date for entry in result.days]
        self.assertEqual(dates, sorted(dates))
        self.assertEqual(len(set(dates)), len(dates))
        absent = result.range_summary.absent_dates
        self.assertTrue(absent)
        self.assertFalse(set(absent) & set(dates))
        self.assertEqual(sorted(set(absent) | set(dates)), period_dates(period))

    def test_entries_carry_the_days_state_and_conditions(self) -> None:
        fixtures = [
            day("grouped", date(2026, 1, 12)),
            day("withheld", date(2026, 1, 13)),
            day("conflict", date(2026, 1, 14)),
            day("early-tie", D),
            day("quarantine-partial", date(2026, 1, 16)),
            day("policy-pending", date(2026, 1, 17)),
            day("failed", date(2026, 1, 18)),
        ]
        publications = [
            ["superseded", "conflicted", "superseded"],
            ("refresh-failed",),
            set(PUBLICATION_NAMES),
            frozenset({"reconciliation-pending", "newer-evidence-pending"}),
            [],
            ["reconciliation-failed"],
            ("conflicted", "refresh-failed"),
        ]
        result = self.composed(WEEK, fixtures, publications)
        self.assertEqual(
            [entry.evidence_conditions for entry in result.days],
            [
                ("duplicate-grouped",),
                ("equal-time-conflict",),
                ("source-conflict",),
                ("equal-time-conflict",),
                (),
                (),
                (),
            ],
        )
        self.assertEqual(
            [entry.publication_conditions for entry in result.days],
            [
                ("conflicted", "superseded"),
                ("refresh-failed",),
                PUBLICATION_NAMES,
                ("newer-evidence-pending", "reconciliation-pending"),
                (),
                ("reconciliation-failed",),
                ("conflicted", "refresh-failed"),
            ],
        )
        self.assertEqual(
            [entry.primary_state for entry in result.days],
            ["measured", "partial", "unresolved", "partial", "partial", "policy-pending", "failed"],
        )
        for entry, fixture in zip(result.days, fixtures, strict=True):
            self.assertEqual(entry.evidence_conditions, fixture.summary.header.evidence_conditions)
        # A crafted day carrying every reported condition a partial day can carry.
        base = epoch_ns(at(D, "06:00:00"))
        summary = crafted(
            D,
            "partial",
            body_json([(base, 72000.5, (1, 2))], [(base + 10**9, (3, 4))]),
            reported=("duplicate-grouped", "equal-time-conflict", "selection-unresolved"),
            extra=("contributing", "unresolved", "in-conflict"),
        )
        fixture = Fixture(
            D,
            "partial",
            ("duplicate-grouped", "equal-time-conflict", "selection-unresolved", "source-conflict"),
            None,
            summary,
        )
        result = self.composed(WEEK, [fixture], [["superseded"]])
        self.assertEqual(result.days[0].evidence_conditions, fixture.conditions)

    def test_valued_day_entry_holds_its_latest_point(self) -> None:
        fixtures = [
            day("measured", date(2026, 1, 12)),
            day("grouped", date(2026, 1, 13)),
            day("early-tie", date(2026, 1, 14)),
            day("quarantine-partial", D),
            day("offset", date(2026, 1, 16)),
        ]
        result = self.composed(WEEK, fixtures)
        self.assertEqual([entry.point for entry in result.days], [f.point for f in fixtures])
        self.assertEqual(
            some(result.days[1].point).record_ids, (some(fixtures[1].point).record_ids)
        )
        self.assertEqual(len(some(result.days[1].point).record_ids), 2)
        self.assertEqual(
            result.days[0].point,
            WeightPoint(
                epoch_ns(at(date(2026, 1, 12), "07:15:00")),
                72500.5,
                (some(fixtures[0].point).record_ids[0],),
            ),
        )
        # The offset day's latest is its later local weighing, 22:30 at -05:00, on the next UTC date.
        self.assertEqual(some(result.days[4].point).instant_ns, epoch_ns("2026-01-17T03:30:00Z"))

    def test_days_without_a_value_have_no_point(self) -> None:
        fixtures = [
            day(recipe, date(2026, 1, 12) + timedelta(days=index))
            for index, recipe in enumerate(
                ("missing", "failed", "quarantined", "policy-pending", "unresolved", "conflict")
            )
        ]
        decoder = decoder_spy()
        with replaced(*decoder):
            result = self.composed(WEEK, fixtures, [["refresh-failed"]] * 6)
        self.assertEqual([entry.point for entry in result.days], [None] * 6)
        self.assertEqual(
            [entry.primary_state for entry in result.days],
            ["missing", "failed", "quarantined", "policy-pending", "unresolved", "unresolved"],
        )
        self.assertEqual(decoder[2].calls, [])
        self.assertIsNone(result.latest)

    def test_partial_and_qualified_days_keep_their_point(self) -> None:
        fixtures = [
            day("quarantine-partial", date(2026, 1, 12)),
            day("early-tie", date(2026, 1, 13)),
        ]
        fixtures += [
            day("measured", date(2026, 1, 14) + timedelta(days=index), 500 + 10 * index)
            for index in range(5)
        ]
        publications = [
            ["refresh-failed"],
            ["conflicted"],
            ["newer-evidence-pending"],
            ["reconciliation-failed"],
            ["reconciliation-pending"],
            ["superseded"],
            list(PUBLICATION_NAMES),
        ]
        result = self.composed(WEEK, fixtures, publications)
        self.assertTrue(all(entry.point is not None for entry in result.days))
        self.assertEqual([entry.primary_state for entry in result.days[:2]], ["partial", "partial"])
        self.assertEqual(result.latest, result.days[-1])
        self.assertFalse(result.range_summary.complete)

    def test_generated_ranges_match_the_model(self) -> None:
        periods = generated_periods()
        self.assertEqual({p.kind for p in periods}, set(range_summary_contract.PERIOD_KINDS))
        self.assertEqual(max(len(period_dates(p)) for p in periods), 366)
        for index, period in enumerate(periods):
            for seed in (index, 1_000 + index):
                with self.subTest(period=period.kind, dates=len(period_dates(period)), seed=seed):
                    fixtures, publications = generated_range(
                        period, seed, density=0.75 if seed < 1_000 else 0.3
                    )
                    self.composed(period, fixtures, publications)


# ---- R9 ----


class R9WithheldLatest(Checks):
    def test_withheld_day_has_an_entry_without_a_point(self) -> None:
        withheld = day("withheld", D)
        self.assertEqual((withheld.state, withheld.point), ("partial", None))
        body = decode_weight_series_body(withheld.summary)
        self.assertIsNone(body.latest)
        self.assertTrue(body.points)
        result = self.composed(WEEK, [day("measured", date(2026, 1, 12)), withheld])
        self.assertEqual(len(result.days), 2)
        self.assertIsNone(result.days[1].point)
        self.assertNotIn(result.days[1].point, body.points)
        # With a group earlier in the day, and with a group at the tied instant's neighbour, still no point.
        base = epoch_ns(at(D, "06:00:00"))
        built = crafted_fixture(
            D,
            "partial",
            [(base, 72000.5, (1, 2)), (base + 60 * 10**9, 72001.5, (3,))],
            [(base + 61 * 10**9, (4, 5))],
        )
        result = self.composed(WEEK, [built])
        self.assertEqual((result.days[0].point, result.latest), (None, None))

    def test_withheld_day_is_valued_partial_not_absent_or_missing(self) -> None:
        withheld, missing = day("withheld", date(2026, 1, 13)), day("missing", date(2026, 1, 14))
        result = self.composed(WEEK, [withheld, missing])
        first, second = result.days
        self.assertEqual((first.primary_state, first.point), ("partial", None))
        self.assertEqual((second.primary_state, second.point), ("missing", None))
        self.assertIn(date(2026, 1, 13), result.range_summary.valued_dates)
        self.assertNotIn(date(2026, 1, 13), result.range_summary.absent_dates)
        self.assertNotIn(date(2026, 1, 14), result.range_summary.valued_dates)
        self.assertNotIn(date(2026, 1, 15), [entry.local_date for entry in result.days])
        self.assertIn(date(2026, 1, 15), result.range_summary.absent_dates)
        self.assertEqual(first.evidence_conditions, ("equal-time-conflict",))


# ---- R10 ----


class R10LatestInRange(Checks):
    def test_latest_is_the_last_entry_with_a_point(self) -> None:
        fixtures = [
            day("measured", date(2026, 1, 12)),
            day("grouped", D),
            day("early-tie", date(2026, 1, 17)),
        ]
        result = self.composed(WEEK, fixtures)
        self.assertEqual(result.latest, result.days[-1])
        self.assertEqual(some(result.latest).local_date, date(2026, 1, 17))
        self.assertEqual(some(result.latest).point, fixtures[-1].point)
        one = self.composed(WEEK, [day("quarantine-partial", D)])
        self.assertEqual(one.latest, one.days[0])

    def test_latest_skips_later_withheld_and_unvalued_days(self) -> None:
        for later in (
            "withheld",
            "missing",
            "failed",
            "quarantined",
            "policy-pending",
            "unresolved",
            "conflict",
        ):
            with self.subTest(later):
                fixtures = [
                    day("measured", date(2026, 1, 12)),
                    day("grouped", date(2026, 1, 13)),
                    day(later, date(2026, 1, 14)),
                    day("withheld", date(2026, 1, 16)),
                    day(later, date(2026, 1, 17)),
                ]
                result = self.composed(
                    WEEK, fixtures, [[], ["refresh-failed"], [], [], ["superseded"]]
                )
                self.assertEqual(result.latest, result.days[1])
                self.assertEqual(some(result.latest).local_date, date(2026, 1, 13))
                self.assertIn(date(2026, 1, 18), result.range_summary.absent_dates)

    def test_range_without_points_has_no_latest(self) -> None:
        for fixtures in (
            [],
            [day("withheld", date(2026, 1, 13))],
            [
                day(r, date(2026, 1, 12) + timedelta(days=i))
                for i, r in enumerate(
                    (
                        "missing",
                        "withheld",
                        "failed",
                        "quarantined",
                        "policy-pending",
                        "unresolved",
                        "withheld",
                    )
                )
            ],
        ):
            with self.subTest(count=len(fixtures)):
                result = self.composed(WEEK, fixtures)
                self.assertIsNone(result.latest)
                self.assertTrue(all(entry.point is None for entry in result.days))

    def test_latest_ignores_instant_order_across_dates(self) -> None:
        # The 15th's last weighing is 22:30 at -05:00 (03:30Z on the 16th); the 16th's is 01:00 at +05:30
        # (19:30Z on the 15th). The later date holds the earlier real-time weighing, and is still the latest.
        earlier_date = derived(
            DaySpec(D, (Weighing(31, "2026-01-16T03:30:00Z", "72800.5", offset="-05:00"),))
        )
        later_date = derived(
            DaySpec(
                date(2026, 1, 16),
                (Weighing(32, "2026-01-15T19:30:00Z", "72700.5", offset="+05:30"),),
            )
        )
        self.assertGreater(some(earlier_date.point).instant_ns, some(later_date.point).instant_ns)
        result = self.composed(WEEK, [earlier_date, later_date])
        self.assertEqual(result.latest, result.days[1])
        self.assertEqual(some(result.latest).local_date, date(2026, 1, 16))
        # Two dates sharing one instant, 23:30Z: 23:30 at +00:00 on the 15th, and 00:30 at +01:00 on the 16th.
        first = derived(DaySpec(D, (Weighing(33, "2026-01-15T23:30:00Z", "72000.5"),)))
        second = derived(
            DaySpec(
                date(2026, 1, 16),
                (Weighing(34, "2026-01-15T23:30:00Z", "72100.5", offset="+01:00"),),
            )
        )
        self.assertEqual(some(first.point).instant_ns, some(second.point).instant_ns)
        result = self.composed(WEEK, [first, second])
        self.assertEqual(some(result.latest).local_date, date(2026, 1, 16))
        # A week whose instants step backwards at every other date, ending on a step back: 23:59 at -12:00 on the
        # 13th, 15th, and 17th, and 00:00 at +14:00 on the 12th, 14th, 16th, and 18th.
        fixtures = []
        for k in range(7):
            on = date(2026, 1, 12) + timedelta(days=k)
            start = datetime.combine(on, datetime.min.time())
            moment = (
                start + timedelta(days=1, hours=11, minutes=59)
                if k % 2
                else start - timedelta(hours=14)
            )
            fixtures.append(
                derived(
                    DaySpec(
                        on,
                        (
                            Weighing(
                                40 + k,
                                moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                f"7000{k}.5",
                                offset="-12:00" if k % 2 else "+14:00",
                            ),
                        ),
                    )
                )
            )
        instants = [some(f.point).instant_ns for f in fixtures]
        self.assertTrue(all(instants[k] > instants[k + 1] for k in range(1, 7, 2)))
        result = self.composed(WEEK, fixtures)
        self.assertEqual(result.latest, result.days[-1])
        self.assertLess(some(some(result.latest).point).instant_ns, max(instants))


# ---- R11 ----


class R11ExactValues(Checks):
    def test_masses_and_instants_are_exact(self) -> None:
        fixtures = [
            derived(DaySpec(date(2026, 1, 12), (Weighing(1, "2026-01-12T07:15:00Z", "72610"),))),
            derived(
                DaySpec(
                    date(2026, 1, 13),
                    (Weighing(2, "2026-01-13T07:15:00.000000001Z", "72500.12345678902"),),
                )
            ),
            derived(
                DaySpec(
                    date(2026, 1, 14), (Weighing(3, "2026-01-14T23:59:59.999999999Z", "72499.99"),)
                )
            ),
        ]
        extremes = [
            (epoch_ns("0001-01-01T00:00:00.000000001Z"), 5e-324),
            (epoch_ns("9999-12-31T23:59:59.999999999Z"), 1.7976931348623157e308),
            (epoch_ns("2026-01-15T07:15:00.123456789Z"), 0.1),
            (epoch_ns("1969-12-31T23:59:59.999999999Z"), 72500.00000000001),
        ]
        for k, (ns, grams) in enumerate(extremes):
            fixtures.append(
                crafted_fixture(D + timedelta(days=k), "measured", [(ns, grams, (k + 10,))])
            )
        result = self.composed(WEEK, fixtures)
        expected = [
            (epoch_ns("2026-01-12T07:15:00Z"), 72610.0),
            (epoch_ns("2026-01-13T07:15:00.000000001Z"), 72500.12345678902),
            (epoch_ns("2026-01-14T23:59:59.999999999Z"), 72499.99),
        ] + extremes
        for entry, (ns, grams) in zip(result.days, expected, strict=True):
            self.assertIs(type(some(entry.point).instant_ns), int)
            self.assertEqual(some(entry.point).instant_ns, ns)
            self.assertIs(type(some(entry.point).weight_grams), float)
            self.assertEqual(bits(some(entry.point).weight_grams), bits(grams))
        self.assertEqual(repr(some(result.days[0].point).weight_grams), "72610.0")

    def test_record_identities_pass_through(self) -> None:
        group = derived(
            DaySpec(
                date(2026, 1, 12),
                (
                    Weighing(905, "2026-01-12T07:15:00Z"),
                    Weighing(17, "2026-01-12T07:15:00Z"),
                    Weighing(400, "2026-01-12T07:15:00Z"),
                ),
            )
        )
        self.assertEqual(some(group.point).record_ids, (17, 400, 905))
        huge = (2**53 + 1, 2**63 + 5, 10**30 + 7)
        built = crafted_fixture(D, "measured", [(epoch_ns(at(D, "07:00:00")), 72000.5, huge)])
        result = self.composed(WEEK, [group, built])
        self.assertEqual(some(result.days[0].point).record_ids, (17, 400, 905))
        self.assertEqual(some(result.days[1].point).record_ids, huge)
        self.assertTrue(all(type(n) is int for n in some(result.days[1].point).record_ids))


# ---- R12 ----


class R12NoAggregate(Checks):
    def test_result_fields_are_exact(self) -> None:
        self.assertEqual(
            [f.name for f in dataclasses.fields(WeightRange)],
            ["composition_version", "range_summary", "days", "latest"],
        )
        self.assertEqual(
            [f.name for f in dataclasses.fields(WeightDay)],
            [
                "local_date",
                "primary_state",
                "evidence_conditions",
                "publication_conditions",
                "point",
            ],
        )
        for cls in (WeightRange, WeightDay):
            for f in dataclasses.fields(cls):
                for banned in ("bytes", "sha", "digest", "complete"):
                    self.assertNotIn(banned, f.name)
                    self.assertNotIn(banned, str(f.type))
        self.assertEqual(
            [f.name for f in dataclasses.fields(WeightPoint)],
            ["instant_ns", "weight_grams", "record_ids"],
        )
        # Every field is required, in this order: none has a default.
        for cls in (WeightRange, WeightDay):
            for f in dataclasses.fields(cls):
                self.assertIs(f.default, dataclasses.MISSING, f.name)
                self.assertIs(f.default_factory, dataclasses.MISSING, f.name)
            count = len(dataclasses.fields(cls))
            with self.assertRaises(TypeError):
                cls(*cast(list[Any], [None] * (count - 1)))
        point = WeightPoint(1, 72500.5, (1,))
        self.assertEqual(
            WeightDay(D, "measured", (), (), point),
            WeightDay(
                local_date=D,
                primary_state="measured",
                evidence_conditions=(),
                publication_conditions=(),
                point=point,
            ),
        )

    def test_no_aggregate_or_judgement_names(self) -> None:
        banned = (
            "average",
            "mean",
            "median",
            "trend",
            "bmi",
            "interpolat",
            "smooth",
            "delta",
            "change",
            "slope",
            "encode",
            "decode",
            "digest",
            "complete",
        )
        names = [name for name in vars(unit) if not name.startswith("_")]
        for cls in (WeightRange, WeightDay, WeightRangeFailure):
            names += [name for name in vars(cls) if not name.startswith("_")]
        self.assertIn("compose_weight_range", names)
        for name in names:
            for word in banned:
                self.assertNotIn(word, name.lower(), name)

    def test_complete_comes_only_from_the_range_summary(self) -> None:
        week = [
            day("measured", date(2026, 1, 12) + timedelta(days=k), 100 + 10 * k) for k in range(7)
        ]
        result = self.composed(WEEK, week)
        self.assertTrue(result.range_summary.complete)
        self.assertFalse(hasattr(result, "complete"))
        withheld = self.composed(WEEK, week[:3] + [day("withheld", D)] + week[4:])
        self.assertFalse(withheld.range_summary.complete)
        qualified = self.composed(WEEK, week, [["refresh-failed"]] + [[]] * 6)
        self.assertFalse(qualified.range_summary.complete)
        self.assertTrue(all(entry.point is not None for entry in qualified.days))
        # The flag is summarize_range's, passed through even when it disagrees with the entries.
        for flag in (True, False):
            spy = range_spy(
                returning(lambda summary, flag=flag: dataclasses.replace(summary, complete=flag))
            )
            with replaced(*spy):
                given = week[:3] + [day("withheld", D)] + week[4:] if flag else week
                self.assertIs(compose(WEEK, range_days(given)).range_summary.complete, flag)


# ---- R13 ----


class R13Representations(Checks):
    def test_reprs_carry_no_dates_or_health_values(self) -> None:
        fixtures = marker_fixtures()
        summary = summarize_range(
            measure="weight-series",
            record_type="weight",
            period=MARKER_PERIOD,
            days=[
                RangeDay(f.summary, tuple(p))
                for f, p in zip(fixtures, MARKER_PUBLICATIONS, strict=True)
            ],
        )
        point = WeightPoint(
            epoch_ns(MARKER_INSTANT), float(MARKER_GRAMS), (MARKER_RECORD, MARKER_RECORD + 1)
        )
        valued = WeightDay(
            MARKER_DAY,
            "partial",
            ("duplicate-grouped", "equal-time-conflict"),
            PUBLICATION_NAMES,
            point,
        )
        unvalued = WeightDay(
            date(2031, 7, 30), "quarantined", ("source-conflict",), ("refresh-failed",), None
        )
        measured = WeightDay(date(2031, 7, 31), "measured", (), (), point)
        self.assertEqual(summary.date_count, 7)
        values = [
            valued,
            unvalued,
            measured,
            WeightRange(COMPOSITION, summary, (valued, unvalued, measured), measured),
            WeightRange(
                COMPOSITION,
                dataclasses.replace(summary, valued_dates=(), absent_dates=()),
                (),
                None,
            ),
        ]
        words = (
            *STATE_NAMES,
            *EVIDENCE_NAMES,
            *PUBLICATION_NAMES,
            "datetime",
            "date(",
            "WeightPoint",
            "RangeSummary",
            "RangePeriod",
            "Coverage",
            "instant",
            "grams",
            "record_ids",
            "1987",
            "2031",
            "b'",
            'b"',
        )
        for value in values:
            with self.subTest(type(value).__name__, days=len(getattr(value, "days", ()))):
                if isinstance(value, WeightRange):  # neither class has a subclass
                    allowed = {
                        value.range_summary.date_count,
                        len(value.days),
                        sum(1 for entry in value.days if entry.point is not None),
                    }
                else:
                    allowed = {
                        0,
                        1,
                        len(value.evidence_conditions),
                        len(value.publication_conditions),
                    }
                for text in (repr(value), str(value), f"{value}", repr([value]), repr((value,))):
                    self.assertTrue(text.lstrip("[(").startswith(type(value).__name__), text)
                    self.assertIn(COMPOSITION, text)
                    # The measure and the record type are each shown, as distinct values: neither the version nor
                    # the measure may stand in for the record type.
                    rest = text.replace(COMPOSITION, "")
                    self.assertIn(MEASURE, rest, text)
                    self.assertRegex(
                        rest.replace(MEASURE, ""),
                        rf"(?<![A-Za-z0-9]){re.escape(RECORD_TYPE)}(?![A-Za-z0-9])",
                        text,
                    )
                    self.assert_marker_free(text)
                    for word in words:
                        self.assertNotIn(word, text)
                    numbers = {int(n) for n in re.findall(r"\d+", text.replace(COMPOSITION, ""))}
                    self.assertLessEqual(numbers, allowed, text)
                    if type(value) is WeightRange and len(allowed) == 3:
                        # The three counts are distinct here (7 dates, 3 entries, 2 with a point), and each is shown.
                        self.assertEqual(numbers & allowed, allowed, text)


# ---- R14 ----


class R14HealthDataFreeFailures(Checks):
    def test_failures_carry_only_their_name(self) -> None:
        fixtures = marker_fixtures()
        result = self.composed(MARKER_PERIOD, fixtures, list(MARKER_PUBLICATIONS))
        self.assertIsNone(result.days[1].point)
        self.assertEqual(result.latest, result.days[2])
        seen: dict[str, list] = {}
        for name, expected, period, days, replacements in failure_cases():
            with self.subTest(name):
                first = self.refused(expected, period, days, replacements)
                second = self.refused(expected, period, days, replacements)
                # Each call raises its own new failure, never one kept from an earlier call.
                self.assertIsNot(first, second)
                seen.setdefault(expected, []).extend((first, second))
        self.assertEqual(set(seen), set(FAILURES))
        for name, failures in seen.items():
            self.assertEqual(len({id(failure) for failure in failures}), len(failures), name)

    def test_caller_raised_failures_are_input_invalid(self) -> None:
        for failure_type in forged_classes() + [SummaryContractFailure, ValueError, TypeError]:
            for payload_kind in ("dict", "text", "subclass"):
                for name in FAILURES:
                    marker = MARKER_TEXT.encode().decode()
                    if payload_kind == "dict":
                        payload = {"synthetic": marker, "failure": name}
                    elif payload_kind == "text":
                        payload = marker
                    else:
                        payload = NamedFailure(name)
                        payload.marker = marker
                    for stage in ("iter", "next"):
                        with self.subTest(
                            type=failure_type.__name__, payload=payload_kind, name=name, stage=stage
                        ):
                            days = RaisingIterable(
                                lambda failure_type=failure_type, payload=payload: forge(
                                    failure_type, payload
                                ),
                                stage,
                            )

                            def check(days=days, payload=payload):
                                failure = self.refused(
                                    INVALID, MARKER_PERIOD, days, extra=[payload]
                                )
                                self.assertIsNot(failure.failure, payload)

                            check()
                            try:
                                raise ValueError(marker, payload)
                            except ValueError:
                                check()
                    if payload_kind != "subclass":
                        break

    def test_forged_refusals_are_input_invalid(self) -> None:
        for failure_type in forged_classes():
            for name in FORGED_NAMES:
                for stage in ("iter", "next"):
                    with self.subTest(type=failure_type.__name__, name=name, stage=stage):
                        days = RaisingIterable(
                            lambda failure_type=failure_type, name=name: forge(
                                failure_type, name.encode().decode()
                            ),
                            stage,
                        )
                        self.refused(INVALID, MARKER_PERIOD, days)
                        try:
                            raise ValueError(MARKER_TEXT)
                        except ValueError:
                            self.refused(INVALID, MARKER_PERIOD, days)
                # The same forgery from inside the caller's iterable, after some valid days.

                with self.subTest(type=failure_type.__name__, after_days=True):
                    try:
                        forged = forge(failure_type, UNSUPPORTED)
                    except ForgeUnsupported as reason:
                        self.skipTest(
                            f"cannot build this module's private exception without its own code: {reason}"
                        )
                    raised = []

                    def forged_after_days(raised=raised, forged=forged):
                        yield from marker_days()[:2]
                        raised.append(forged)
                        raise forged

                    self.refused(INVALID, MARKER_PERIOD, forged_after_days(), extra=[forged])
                    self.assertEqual(len(raised), 1)
                    self.assertIs(raised[0], forged)

    def test_poisoned_exception_subclasses_are_never_inspected(self) -> None:
        # A caller's or a dependency's exception is classified by its exact type alone. Each hook records any use
        # while the operation runs, then raises: `__str__`, `__repr__`, `__getattribute__`, `__eq__`, `__hash__`, and
        # the `args`, `__class__`, and `failure` properties. No use may be recorded, in either phase.
        good = marker_days()
        for base in forged_classes() + [SummaryContractFailure, ValueError, CallerBase]:
            for hook in INSPECTION_HOOKS:
                with self.subTest(base=base.__name__, hook=hook, phase=1):
                    for stage in ("iter", "next"):
                        INSPECTIONS.clear()
                        self.refused(
                            INVALID,
                            MARKER_PERIOD,
                            RaisingIterable(
                                lambda base=base, hook=hook: inspectable(base, hook), stage
                            ),
                            armed=True,
                        )
                        self.assertEqual(INSPECTIONS, [])
                for spy, at in ((range_spy, 1), (decoder_spy, 1), (decoder_spy, 3)):
                    with self.subTest(
                        base=base.__name__, hook=hook, phase=2, stand_in=spy.__name__, at=at
                    ):
                        INSPECTIONS.clear()
                        self.refused(
                            INVARIANT,
                            MARKER_PERIOD,
                            good,
                            [
                                spy(
                                    raising(
                                        lambda base=base, hook=hook: inspectable(base, hook), at=at
                                    )
                                )
                            ],
                            armed=True,
                        )
                        self.assertEqual(INSPECTIONS, [])

    def test_base_exceptions_and_groups_are_classified_by_phase(self) -> None:
        good = marker_days()
        factories = [
            ("BaseException", lambda: CallerBase(MARKER_TEXT)),
            (
                "BaseExceptionGroup",
                lambda: BaseExceptionGroup(MARKER_TEXT, [CallerBase(MARKER_TEXT)]),
            ),
            ("ExceptionGroup", lambda: ExceptionGroup(MARKER_TEXT, [ValueError(MARKER_TEXT)])),
            (
                "group of control",
                lambda: BaseExceptionGroup(MARKER_TEXT, [KeyboardInterrupt(MARKER_TEXT)]),
            ),
            (
                "group of refusals",
                lambda: ExceptionGroup(
                    MARKER_TEXT,
                    [
                        RangeSummaryFailure("range-input-invalid"),
                        WeightSeriesFailure("weight-series-input-invalid"),
                    ],
                ),
            ),
        ]
        for name, factory in factories:
            for stage in ("iter", "next"):
                with self.subTest(name, phase=1, stage=stage):
                    self.refused(INVALID, MARKER_PERIOD, RaisingIterable(factory, stage))
            for spy, at in ((range_spy, 1), (decoder_spy, 1), (decoder_spy, 2)):
                with self.subTest(name, phase=2, stand_in=spy.__name__, at=at):
                    self.refused(INVARIANT, MARKER_PERIOD, good, [spy(raising(factory, at=at))])
        # An unexpected exception in the unit's own phase-2 code. R7 names hashlib.sha256; while it raises, a unit
        # that calls it must refuse with weight-range-invariant-violated and leak nothing. A unit that bound the
        # function before the call never sees the stand-in, and must compose as usual.
        # While the process-wide hashlib.sha256 raises, both dependency calls answer with genuine results computed
        # beforehand, so the injected fault can arise only in the unit's own code.
        fixtures = marker_fixtures()
        expected = expected_range(MARKER_PERIOD, fixtures, list(MARKER_PUBLICATIONS))
        bodies = {id(f.summary): decode_weight_series_body(f.summary) for f in fixtures}
        for name, factory in [
            ("ValueError", lambda: ValueError(MARKER_TEXT, MARKER_GRAMS))
        ] + factories[:3]:
            with self.subTest(name, phase=2, own_code="hashlib.sha256"):
                raised = []
                genuine = hashlib.sha256

                def failing_digest(
                    *args, genuine=genuine, factory=factory, raised=raised, **kwargs
                ):
                    # Only a call whose immediate caller is in the unit's own module is injected. Every other
                    # caller, such as a dependency's own use, gets the genuine function.
                    if sys._getframe(1).f_globals.get("__name__") != unit.__name__:
                        return genuine(*args, **kwargs)
                    exception = factory()
                    raised.append(exception)
                    raise exception

                range_stand_in = range_spy(lambda spy, args, kwargs: expected.range_summary)
                decoder_stand_in = decoder_spy(
                    lambda spy, args, kwargs: bodies[id(spy.bound[-1]["summary"])]
                )
                with contextlib.ExitStack() as stack:
                    stack.enter_context(replaced(*range_stand_in))
                    stack.enter_context(replaced(*decoder_stand_in))
                    stack.enter_context(replaced(hashlib, "sha256", failing_digest))
                    try:
                        result = compose(MARKER_PERIOD, good)
                    except Exception as failure:
                        outcome = failure
                    else:
                        outcome = result
                if isinstance(outcome, BaseException):
                    self.check_failure(outcome, INVARIANT, [MARKER_PERIOD, good], raised)
                    self.assertTrue(raised, "the unit refused although its digest never raised")
                else:
                    self.assertEqual(raised, [])
                    self.assertEqual(outcome, expected)

    def test_process_control_propagates(self) -> None:
        good = marker_days()
        for control in CONTROL:
            for subtype in (control, type("CallerControl", (control,), {})):
                for source in ("iter", "next", "range", "decoder"):
                    for inside_handler in (False, True):
                        with self.subTest(
                            control=subtype.__name__, source=source, handler=inside_handler
                        ):
                            raised = subtype(MARKER_TEXT)
                            replacements = []
                            if source in ("iter", "next"):
                                days = RaisingIterable(lambda raised=raised: raised, source)
                            else:
                                days = good
                                spy = range_spy if source == "range" else decoder_spy
                                replacements = [
                                    spy(
                                        raising(
                                            lambda raised=raised: raised,
                                            at=1 if source == "range" else 2,
                                        )
                                    )
                                ]

                            def check(replacements=replacements, days=days, raised=raised):
                                with contextlib.ExitStack() as stack:
                                    for module, name, stand_in in replacements:
                                        stack.enter_context(replaced(module, name, stand_in))
                                    try:
                                        compose(MARKER_PERIOD, days)
                                    except BaseException as caught:
                                        self.assertIs(caught, raised)
                                    else:
                                        self.fail("process control was swallowed")

                            if inside_handler:
                                try:
                                    raise ValueError(MARKER_TEXT)
                                except ValueError:
                                    check()
                            else:
                                check()

    def test_dependency_failures_are_translated(self) -> None:
        good = marker_days()
        names = (
            *range_summary_contract.FAILURES,
            *derive_weight_series.FAILURES,
            *FAILURES,
            MARKER_TEXT,
        )
        for name in names:
            with self.subTest(dependency="summarize_range", name=name):
                spy = range_spy(raising(lambda name=name: forge(RangeSummaryFailure, name)))
                self.refused(INVALID, MARKER_PERIOD, good, [spy])
                self.assertEqual(len(spy[2].calls), 1)
            for at in (1, 2, 3):
                with self.subTest(dependency="decoder", name=name, at=at):
                    spy = decoder_spy(
                        raising(lambda name=name: forge(WeightSeriesFailure, name), at=at)
                    )
                    self.refused(INVALID, MARKER_PERIOD, good, [spy])
                    self.assertEqual(len(spy[2].calls), at)
        # The published dependencies' own refusals, raised by the real calls.
        fixtures = marker_fixtures()
        third = fixtures[2].summary
        broken = with_body(
            third, some(third.body_bytes).replace(b'"weight_grams":', b'"weight_grams": ')
        )
        for name, days in (
            ("real range refusal", good[::-1]),
            ("real decoder refusal", good[:2] + [RangeDay(broken, ())]),
        ):
            with self.subTest(name):
                self.refused(INVALID, MARKER_PERIOD, days)

        # An exact dependency refusal is classified by its type alone: a payload that records any use stays unused.
        for spy, cls in ((range_spy, RangeSummaryFailure), (decoder_spy, WeightSeriesFailure)):
            for at in (1,) if cls is RangeSummaryFailure else (1, 2, 3):
                for failure_attribute in (False, True):
                    with self.subTest(
                        payload=cls.__name__, at=at, failure_attribute=failure_attribute
                    ):
                        INSPECTIONS.clear()
                        self.refused(
                            INVALID,
                            MARKER_PERIOD,
                            good,
                            [
                                spy(
                                    raising(
                                        lambda cls=cls, flag=failure_attribute: forge(
                                            cls, RecordingPayload(), flag
                                        ),
                                        at=at,
                                    )
                                )
                            ],
                            armed=True,
                        )
                        self.assertEqual(INSPECTIONS, [])
        # An exact refusal is classified by its type alone, even with empty arguments or no failure attribute.
        for spy, cls in ((range_spy, RangeSummaryFailure), (decoder_spy, WeightSeriesFailure)):
            for variant in ("empty args", "no failure attribute"):
                for at in (1,) if cls is RangeSummaryFailure else (1, 3):
                    with self.subTest(exact=cls.__name__, variant=variant, at=at):
                        self.refused(
                            INVALID,
                            MARKER_PERIOD,
                            good,
                            [
                                spy(
                                    raising(
                                        lambda cls=cls, variant=variant: exact_refusal(
                                            cls, variant
                                        ),
                                        at=at,
                                    )
                                )
                            ],
                        )

    def test_unexpected_dependency_results_are_invariant_violated(self) -> None:
        good = marker_days()
        range_subclass = type("RangeFailureSubclass", (RangeSummaryFailure,), {})
        series_subclass = type("SeriesFailureSubclass", (WeightSeriesFailure,), {})
        raised: list[tuple[str, Callable[[], BaseException]]] = [
            ("ValueError", lambda: ValueError(MARKER_TEXT)),
            ("TypeError", lambda: TypeError(MARKER_TEXT)),
            ("SummaryContractFailure", lambda: SummaryContractFailure("summary-input-invalid")),
            ("NotImplementedError", lambda: NotImplementedError(MARKER_TEXT)),
        ]
        raised += [
            (f"{cls.__name__}({name})", lambda cls=cls, name=name: forge(cls, name))
            for cls in own_exception_classes()
            for name in FAILURES
        ]
        for name, factory in raised + [
            ("range subclass", lambda: range_subclass("range-input-invalid")),
            ("series failure", lambda: WeightSeriesFailure("weight-series-input-invalid")),
        ]:
            with self.subTest(dependency="summarize_range", raised=name):
                self.refused(INVARIANT, MARKER_PERIOD, good, [range_spy(raising(factory))])
        for name, factory in raised + [
            ("series subclass", lambda: series_subclass("weight-series-input-invalid")),
            ("range failure", lambda: RangeSummaryFailure("range-input-invalid")),
        ]:
            for at in (1, 2):
                with self.subTest(dependency="decoder", raised=name, at=at):
                    self.refused(
                        INVARIANT, MARKER_PERIOD, good, [decoder_spy(raising(factory, at=at))]
                    )
        loose_summary = type("LooseRangeSummary", (RangeSummary,), {})
        range_results = [
            (
                "subclass",
                lambda s: loose_summary(*[getattr(s, f.name) for f in dataclasses.fields(s)]),
            ),
            ("None", lambda s: None),
            ("dict", lambda s: dataclasses.asdict(s)),
            ("tuple", lambda s: dataclasses.astuple(s)),
            (
                "namespace",
                lambda s: types.SimpleNamespace(
                    **{f.name: getattr(s, f.name) for f in dataclasses.fields(s)}
                ),
            ),
        ]
        for name, change in range_results:
            with self.subTest(dependency="summarize_range", result=name):
                self.refused(INVARIANT, MARKER_PERIOD, good, [range_spy(returning(change))])
        loose_body = type("LooseBody", (WeightSeriesBody,), {})
        loose_point = type("LoosePoint", (WeightPoint,), {})
        point = WeightPoint(epoch_ns(MARKER_INSTANT), float(MARKER_GRAMS), (MARKER_RECORD,))
        body_results = [
            ("None", lambda b: None),
            ("subclass", lambda b: loose_body(b.latest, b.points, b.ties)),
            ("tuple", lambda b: (b.latest, b.points, b.ties)),
            ("point", lambda b: b.latest or point),
            ("dict", lambda b: {"latest": b.latest, "points": b.points, "ties": b.ties}),
            (
                "tie latest",
                lambda b: WeightSeriesBody(
                    cast(Any, WeightTie(point.instant_ns, point.record_ids)), b.points, b.ties
                ),
            ),
            (
                "point subclass latest",
                lambda b: WeightSeriesBody(
                    loose_point(*dataclasses.astuple(point)), b.points, b.ties
                ),
            ),
            (
                "tuple latest",
                lambda b: WeightSeriesBody(cast(Any, dataclasses.astuple(point)), b.points, b.ties),
            ),
            ("text latest", lambda b: WeightSeriesBody(cast(Any, MARKER_TEXT), b.points, b.ties)),
            ("false latest", lambda b: WeightSeriesBody(cast(Any, False), b.points, b.ties)),
        ]
        for name, change in body_results:
            for at in (1, 3):
                with self.subTest(dependency="decoder", result=name, at=at):
                    self.refused(
                        INVARIANT, MARKER_PERIOD, good, [decoder_spy(returning(change, at=at))]
                    )

    def test_active_handler_contexts_are_discarded(self) -> None:
        for name, expected, period, days, replacements in failure_cases():
            with self.subTest(name):
                self.in_contexts(
                    lambda expected=expected, period=period, days=days, replacements=replacements: (
                        self.refused(expected, period, days, replacements)
                    )
                )
        for factory in (lambda: WeightRangeFailure(UNSUPPORTED), lambda: CallerBase(MARKER_TEXT)):
            for stage in ("iter", "next"):
                with self.subTest(caller_raised=stage):
                    self.in_contexts(
                        lambda factory=factory, stage=stage: self.refused(
                            INVALID, MARKER_PERIOD, RaisingIterable(factory, stage)
                        )
                    )


if __name__ == "__main__":
    unittest.main()
