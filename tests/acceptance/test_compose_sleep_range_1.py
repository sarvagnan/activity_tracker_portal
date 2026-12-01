"""Acceptance tests for `compose-sleep-range@1`.

Requirement numbers refer to `packs/compose-sleep-range-1.spec.md`. Every input is synthetic. Daily summaries come
from two sources. Realistic days are derived by the published `derive_sleep_summary.derive_sleep_summary` from
Canonical Revisions that the published `interpret_source_projection.interpret` and `interpret_sleep_session.PROCESSOR`
build from synthetic projection/v1 Sleep Session projections; the generated histories and the large day are the
published `derive-sleep-summary@1` pack's own generators, imported from its frozen suite. Edge cases (long totals,
full years, no-value states, collisions, unsupported versions, malformed bodies) are built with the published
`summary_contract.build_summary` from bodies this file writes itself, or by replacing fields of a built summary.

Expected results come from a model in this file: an integer sweep over the fixtures' session and stage instants gives
each day's figures, a separate pairwise check gives the collisions, and the entries and total follow from those, never
from the bodies or the unit's output. For derived days, the derive pack's own model only says which sessions
contribute; this file computes every figure. Markers show that failures, tracebacks, and reprs carry no input. The
unit's own source is read statically, scope by scope and, in class bodies and for declared global or nonlocal names,
in statement order, for private names of the published modules, including literal dynamic imports. The suite replaces
no dependency class, only the functions `range_summary_contract.summarize_range` and `hashlib.sha256` during a call;
the replaced digest raises only for calls made from the unit's own module. Published refusals are built only through
their documented constructors with a documented name; private ones through the first C-level allocator in their MRO.
"""

from __future__ import annotations

import ast
import collections
import collections.abc
import contextlib
import dataclasses
import functools
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import traceback
import types
import unittest
import weakref
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any, cast

import test_derive_sleep_summary_1 as D  # the published derive-sleep-summary@1 pack: fixture generators only

from activity_tracker_portal import compose_sleep_range as unit
from activity_tracker_portal import derive_sleep_summary, range_summary_contract, summary_contract
from activity_tracker_portal.compose_sleep_range import (
    ASLEEP_CODES,
    AWAKE_CODES,
    COMPOSITION_VERSION,
    FAILURES,
    MEASURE,
    RECORD_TYPE,
    STAGE_CODES,
    SUPPORTED_DERIVATION_VERSIONS,
    UNCLASSIFIED_CODES,
    SleepDay,
    SleepFigures,
    SleepRange,
    SleepRangeFailure,
    compose_sleep_range,
)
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
)

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
CONTRACT = json.loads(
    (ROOT / "governance/scopes/compose-sleep-range.1.json").read_text(encoding="utf-8")
)
EFFECTS = json.loads(
    (ROOT / "packs/compose-sleep-range-1.effects.json").read_text(encoding="utf-8")
)
SCOPE_MAP = (ROOT / "docs/governance/scope-map.md").read_text(encoding="utf-8")

V1 = "compose-sleep-range@1"
DERIVE_V1 = "derive-sleep-summary@1"
DERIVE_V2 = "derive-sleep-summary@2"
PROCESSOR = "interpret-sleep-session@1"
INVALID = "sleep-range-input-invalid"
UNSUPPORTED = "sleep-range-derivation-unsupported"
VIOLATED = "sleep-range-invariant-violated"

NS = 10**9
MIN = 60 * NS
HOUR = 3600 * NS
DAY = D.DAY  # 2026-01-16
ONE = timedelta(days=1)
SEED = 20261201

# The spec's vocabularies, written out independently of the modules.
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
NO_VALUE_STATES = ("missing", "failed", "quarantined", "policy-pending", "unresolved")
PUBLICATION_NAMES = (
    "conflicted",
    "newer-evidence-pending",
    "reconciliation-failed",
    "reconciliation-pending",
    "refresh-failed",
    "superseded",
)
ASLEEP = frozenset((2, 4, 5, 6))
AWAKE = frozenset((1, 3, 7))
FIGURE_FIELDS = [
    "session_count",
    "overlapping_session_count",
    "covered_ns",
    "asleep_ns",
    "awake_ns",
    "unclassified_ns",
    "unstaged_ns",
    "mixed_stage_ns",
    "overlap_ns",
    "stage_ns",
]
DAY_FIELDS = [
    "local_date",
    "primary_state",
    "evidence_conditions",
    "publication_conditions",
    "figures",
]
RANGE_FIELDS = ["composition_version", "range_summary", "days", "total", "complete"]
SESSION_KEYS = (
    "record_id",
    "start_time",
    "end_time",
    "duration_ns",
    "asleep_ns",
    "awake_ns",
    "unclassified_ns",
    "unstaged_ns",
    "mixed_stage_ns",
    "stage_ns",
)
TOTAL_KEYS = (
    "session_count",
    "overlapping_session_count",
    "covered_ns",
    "overlap_ns",
    "asleep_ns",
    "awake_ns",
    "unclassified_ns",
    "unstaged_ns",
    "mixed_stage_ns",
    "stage_ns",
)

# Markers: no failure, traceback, or repr of this unit's classes may show them.
MARKER_RECORD = 8_314_159_265
MARKER_DAY = date(2026, 3, 14)
MARKER_FRACTION = 535_897_932
MARKER_INSTALLATION = "installation-marker-synthetic"
MARKER_SEQUENCE = 7_314_159
MARKER_POLICY = 'fallback-timezone:[["synthetic-policy-marker"],"2025b"]'
MARKER_TEXT = "synthetic-health-marker"


# ---- The suite's own RFC 8785 encoder ----


def canonical(value) -> str:
    """RFC 8785 text of a JSON value of null, booleans, integers, strings, lists, and objects."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        out = []
        for ch in value:
            if ch in '"\\':
                out.append("\\" + ch)
            elif ch in "\b\f\n\r\t":
                out.append({"\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t"}[ch])
            elif ord(ch) < 0x20:
                out.append(f"\\u{ord(ch):04x}")
            else:
                out.append(ch)
        return '"' + "".join(out) + '"'
    if isinstance(value, list):
        return "[" + ",".join(canonical(item) for item in value) + "]"
    if isinstance(value, dict):
        items = sorted(value.items(), key=lambda item: list(item[0].encode("utf-16-be")))
        return "{" + ",".join(canonical(k) + ":" + canonical(v) for k, v in items) + "}"
    raise TypeError(type(value).__name__)


def encoded(value) -> bytes:
    return canonical(value).encode("utf-8")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def known[T](value: T | None) -> T:
    """A fixture value the fixture itself guarantees is present; for the type checker only, it changes nothing."""
    return cast(T, value)


# BaseException's own `args` descriptor: payloads go in, and are read back, through it, never through a property a
# class may define.
BASE_ARGS: Any = BaseException.__dict__["args"]


def decimal(value: int) -> str:
    """Decimal text of a positive identity of any size, without Python's integer-string conversion limit."""
    chunks = []
    while value >= 10**9:
        value, rest = divmod(value, 10**9)
        chunks.append(f"{rest:09d}")
    return str(value) + "".join(reversed(chunks))


HUGE_ID = (
    10**4999
)  # a positive identity of 5000 digits: summary-contract@1 and derive-sleep-summary@1 write it


# ---- The model: each day's figures by an integer sweep over session and stage instants ----


def sweep(sessions) -> dict:
    """Exact figures for a set of sessions, given as facts with start, end, and (start, end, code) stages."""
    deltas: dict[int, list[int]] = collections.defaultdict(lambda: [0] * 9)
    for item in sessions:
        deltas[item.start][8] += 1
        deltas[item.end][8] -= 1
        for s, e, code in item.stages:
            deltas[s][code] += 1
            deltas[e][code] -= 1
    counts = [0] * 9
    out = collections.Counter()
    stage = [0] * 8
    points = sorted(deltas)
    for here, following in zip(points, points[1:], strict=False):
        for index, change in enumerate(deltas[here]):
            counts[index] += change
        if counts[8] == 0:
            continue
        length = following - here
        codes = [code for code in range(8) if counts[code]]
        out["covered"] += length
        if not codes:
            out["unstaged"] += length
        elif len(codes) == 1:
            stage[codes[0]] += length
        else:
            out["mixed"] += length
        if any(code in ASLEEP for code in codes):
            out["asleep"] += length
        elif any(code in AWAKE for code in codes):
            out["awake"] += length
        else:
            out["unclassified"] += length
    return {
        "covered": out["covered"],
        "asleep": out["asleep"],
        "awake": out["awake"],
        "unclassified": out["unclassified"],
        "unstaged": out["unstaged"],
        "mixed": out["mixed"],
        "stage": tuple(stage),
    }


def overlaps(first, second) -> bool:
    return max(first.start, second.start) < min(first.end, second.end)


def ordered(sessions) -> list:
    return sorted(sessions, key=lambda item: (item.start, item.end, item.record_id))


def overlapping_count(sessions) -> int:
    items = list(sessions)
    return sum(
        1 for item in items if any(other is not item and overlaps(item, other) for other in items)
    )


def figures_text(own: dict) -> dict:
    return {
        "asleep_ns": str(own["asleep"]),
        "awake_ns": str(own["awake"]),
        "unclassified_ns": str(own["unclassified"]),
        "unstaged_ns": str(own["unstaged"]),
        "mixed_stage_ns": str(own["mixed"]),
        "stage_ns": {str(code): str(length) for code, length in enumerate(own["stage"]) if length},
    }


def body_value(sessions) -> dict:
    """The derive-sleep-summary@1 body layout for these sessions, written by this file from the sweep."""
    items = ordered(sessions)
    listed = []
    for item in items:
        own = sweep([item])
        assert own["covered"] == item.end - item.start
        listed.append(
            {
                "record_id": decimal(item.record_id),
                "start_time": item.start_text,
                "end_time": item.end_text,
                "duration_ns": str(item.end - item.start),
                **figures_text(own),
            }
        )
    total = sweep(items)
    totals = {
        "session_count": len(items),
        "overlapping_session_count": overlapping_count(items),
        "covered_ns": str(total["covered"]),
        "overlap_ns": str(sum(item.end - item.start for item in items) - total["covered"]),
        **figures_text(total),
    }
    return {"sessions": listed, "totals": totals}


def body_dict(sessions) -> dict:
    """A fresh, independently mutable copy of `body_value`."""
    return json.loads(encoded(body_value(sessions)))


def figures_model(sessions) -> SleepFigures:
    total = sweep(sessions)
    return SleepFigures(
        session_count=len(sessions),
        overlapping_session_count=overlapping_count(sessions),
        covered_ns=total["covered"],
        asleep_ns=total["asleep"],
        awake_ns=total["awake"],
        unclassified_ns=total["unclassified"],
        unstaged_ns=total["unstaged"],
        mixed_stage_ns=total["mixed"],
        overlap_ns=sum(item.end - item.start for item in sessions) - total["covered"],
        stage_ns=tuple((code, total["stage"][code]) for code in range(8)),
    )


def summed(figures) -> SleepFigures | None:
    figures = [item for item in figures if item is not None]
    if not figures:
        return None
    values = {name: sum(getattr(item, name) for item in figures) for name in FIGURE_FIELDS[:-1]}
    stage = tuple((code, sum(item.stage_ns[code][1] for item in figures)) for code in range(8))
    return SleepFigures(**values, stage_ns=stage)


def withheld_model(valued) -> set[date]:
    """Dates whose sessions repeat or overlap a session of another date: valued is [(date, sessions)].

    Pairwise over dates whose session spans meet, independently of any sweep."""
    out: set[date] = set()
    by_record: dict[int, set[date]] = collections.defaultdict(set)
    for day, sessions in valued:
        for item in sessions:
            by_record[item.record_id].add(day)
    for days in by_record.values():
        if len(days) > 1:
            out |= days
    spans = sorted(
        (min(s.start for s in sessions), max(s.end for s in sessions), day, sessions)
        for day, sessions in valued
        if sessions
    )
    for index, (_, first_end, first_day, first) in enumerate(spans):
        for start, _, other_day, other in spans[index + 1 :]:
            if start >= first_end:
                break
            if any(overlaps(x, y) for x in first for y in other):
                out |= {first_day, other_day}
    return out


# ---- Fixtures: realistic derived days and built days ----


@dataclasses.dataclass(frozen=True)
class Fixture:
    """One daily summary and the sessions its body lists, as facts (none for a day without a value)."""

    summary: HealthSummary
    sessions: tuple = ()

    @property
    def local_date(self) -> date:
        return self.summary.header.local_date


POSITIONS = D.POSITIONS
CARRIES = {
    "contributing": (True, True, True),
    "unresolved": (True, True, True),
    "in-conflict": (False, False, False),
    "policy-pending": (True, True, True),
    "failed": (False, True, False),
    "quarantined": (True, True, True),
}
STATE_EVIDENCE = {
    "missing": (),
    "failed": ("failed",),
    "quarantined": ("quarantined",),
    "policy-pending": ("policy-pending",),
    "unresolved": ("unresolved",),
}


def evidence_entries(
    record_ids, extra=(), processor=PROCESSOR, policy="none"
) -> list[EvidenceEntry]:
    entries = [
        EvidenceEntry(rid, 50_000 + rid, 90_000 + rid, "contributing", processor, policy)
        for rid in record_ids
    ]
    for index, standing in enumerate(extra):
        rid = 900_000_000 + 10 * index
        has_outcome, has_processor, has_policy = CARRIES[standing]
        entries.append(
            EvidenceEntry(
                rid,
                rid + 1,
                rid + 2 if has_outcome else None,
                standing,
                processor if has_processor else None,
                "none" if has_policy else None,
            )
        )
    return entries


def build(
    local_date: date,
    body: bytes | None,
    record_ids,
    extra=(),
    *,
    derivation: str = DERIVE_V1,
    processor: str = PROCESSOR,
    conditions=(),
    positions=POSITIONS,
    policy: str = "none",
    measure: str = "sleep-summary",
    record_type: str = "sleep-session",
) -> HealthSummary:
    return build_summary(
        measure=measure,
        record_type=record_type,
        local_date=local_date,
        derivation_version=derivation,
        processor_version=processor,
        source_selection_policy=None,
        evidence=evidence_entries(record_ids, extra, processor, policy),
        reported_conditions=tuple(conditions),
        positions=positions,
        body=body,
    )


def built(local_date: date, sessions=(), extra=(), **changes) -> Fixture:
    """A summary built by summary-contract@1 with a body this file writes for `sessions`."""
    sessions = tuple(sessions)
    body = encoded(body_value(sessions)) if sessions else None
    summary = build(local_date, body, [item.record_id for item in sessions], extra, **changes)
    expected_state = ("partial" if extra else "measured") if sessions else None
    if expected_state is not None and summary.header.primary_state != expected_state:
        raise AssertionError("fixture state differs")
    return Fixture(summary, sessions)


def no_value(local_date: date, state: str, **changes) -> Fixture:
    fixture = built(local_date, (), STATE_EVIDENCE[state], **changes)
    if fixture.summary.header.primary_state != state:
        raise AssertionError("fixture state differs")
    return fixture


KEEP = object()
DELETE = object()


def forged(summary: HealthSummary, body=KEEP, **header_changes) -> HealthSummary:
    """The summary with another body and, unless given, the matching digest, or other header fields."""
    if body is not KEEP and "body_sha256" not in header_changes:
        header_changes["body_sha256"] = None if body is None else sha(cast(bytes, body))
    header = dataclasses.replace(summary.header, **header_changes)
    return dataclasses.replace(
        summary, header=header, body_bytes=summary.body_bytes if body is KEEP else body
    )


def with_body(local_date: date, body, contributors: int = 1, extra=()) -> HealthSummary:
    """A summary whose body is `body` (a dict or bytes): built by summary-contract@1 when it accepts the bytes,
    otherwise forged onto a built summary with the body's digest."""
    data = encoded(body) if isinstance(body, dict) else body
    ids = list(range(1, contributors + 1))
    try:
        return build(local_date, data, ids, extra)
    except SummaryContractFailure:
        base = build(local_date, b"{}", ids, extra)
        return forged(base, data)


def simple(record_id: int, start: int, end: int, *stages, **changes):
    return D.simple(record_id, start, end, *stages, **changes)


@functools.cache
def _derived(local_date: date, nights: tuple, policies: tuple) -> Fixture:
    summary = derive_sleep_summary.derive_sleep_summary(
        local_date=local_date,
        processor_version=PROCESSOR,
        evidence=[D.evidence_of(item) for item in nights],
        policies=list(policies),
        positions=POSITIONS,
    )
    expected = D.model(local_date, list(nights), list(policies))
    if expected.failure is not None:
        raise AssertionError("fixture: the derive pack's model refuses this day")
    ids = {entry[0] for entry in expected.entries if entry[3] == "contributing"}
    sessions = tuple(item for item in nights if item.record_id in ids)
    # Fixture checks: the derived body is the body this file's sweep writes for the contributing sessions.
    if sessions:
        if json.loads(summary.body_bytes) != body_value(sessions):
            raise AssertionError("fixture: the derived body differs from this file's model")
    elif summary.body_bytes is not None:
        raise AssertionError("fixture: a body without contributing sessions")
    return Fixture(summary, sessions)


def derived(local_date: date, nights=(), policies=()) -> Fixture:
    """A summary derived by the published derive-sleep-summary@1 from these nights' Canonical Revisions."""
    return _derived(local_date, tuple(nights), tuple(policies))


def derived_large(local_date: date, nights) -> Fixture:
    """A measured day derived by the published unit for nights with identities of thousands of digits."""
    summary = derive_sleep_summary.derive_sleep_summary(
        local_date=local_date,
        processor_version=PROCESSOR,
        evidence=[D.evidence_of(item) for item in nights],
        policies=[],
        positions=POSITIONS,
    )
    if summary.header.primary_state != "measured" or json.loads(summary.body_bytes) != body_value(
        nights
    ):
        raise AssertionError("fixture: the large-identity day differs from this file's model")
    if (
        summary_contract.decode_summary(
            summary.header_bytes, summary.evidence_bytes, summary.body_bytes
        )
        != summary
    ):
        raise AssertionError(
            "fixture: summary-contract@1 does not round-trip the large-identity day"
        )
    return Fixture(summary, tuple(nights))


def large_fixture() -> Fixture:
    if not LARGE:
        nights = D.large_nights()
        summary = derive_sleep_summary.derive_sleep_summary(
            local_date=DAY,
            processor_version=PROCESSOR,
            evidence=[D.evidence_of(item) for item in nights],
            policies=[D.policy(1, D.ORIGIN_A, D.ORIGIN_B)],
            positions=POSITIONS,
        )
        # The derive pack shows every session of its large day contributes under this policy.
        assert (
            summary.header.primary_state == "measured"
            and summary.header.coverage.contributing == len(nights)
        )
        LARGE.append(Fixture(summary, tuple(nights)))
    return LARGE[0]


LARGE: list = []


def custom(first: date, last: date) -> RangePeriod:
    return RangePeriod("custom", first, last)


def dates_of(period: RangePeriod) -> list[date]:
    return [
        date.fromordinal(n)
        for n in range(period.first_date.toordinal(), period.last_date.toordinal() + 1)
    ]


def range_days(entries) -> list[RangeDay]:
    """RangeDays for (fixture, publication) pairs or bare fixtures; publication conditions as lists."""
    out = []
    for entry in entries:
        fixture, publication = entry if isinstance(entry, tuple) else (entry, ())
        out.append(RangeDay(fixture.summary, list(publication)))
    return out


def expected_range(period: RangePeriod, entries) -> SleepRange:
    """The model of R5-R11 for (fixture, publication) pairs."""
    pairs = [entry if isinstance(entry, tuple) else (entry, ()) for entry in entries]
    days = [RangeDay(fixture.summary, tuple(publication)) for fixture, publication in pairs]
    range_summary = summarize_range(
        measure="sleep-summary", record_type="sleep-session", period=period, days=days
    )
    valued = [
        (f.local_date, f.sessions) for f, _ in pairs if f.summary.header.primary_state in VALUED
    ]
    withheld = withheld_model(valued)
    out = []
    for fixture, publication in pairs:
        header = fixture.summary.header
        figures = None
        if header.primary_state in VALUED and header.local_date not in withheld:
            figures = figures_model(fixture.sessions)
        out.append(
            SleepDay(
                header.local_date,
                header.primary_state,
                header.evidence_conditions,
                tuple(name for name in PUBLICATION_NAMES if name in set(publication)),
                figures,
            )
        )
    return SleepRange(
        V1,
        range_summary,
        tuple(out),
        summed(day.figures for day in out),
        range_summary.complete and not withheld,
    )


# ---- Stand-ins for the range dependency ----


@contextlib.contextmanager
def summarize_replaced(stand_in):
    """Replace `range_summary_contract.summarize_range`, which the unit must call through its module (R5)."""
    real = range_summary_contract.summarize_range
    range_summary_contract.summarize_range = stand_in
    try:
        yield
    finally:
        range_summary_contract.summarize_range = real


class Recorder:
    """A stand-in that records each call and then returns the real result, a given value, or raises."""

    def __init__(self, raised=None, returned=KEEP):
        self.calls: list = []
        self.raised = raised
        self.returned = returned
        self.fired = None

    def __call__(self, *args, **kwargs):
        self.calls.append((args, dict(kwargs)))
        if self.raised is not None:
            value = self.raised() if type(self.raised) is type else self.raised
            self.fired = value
            raise value
        if self.returned is not KEEP:
            return self.returned
        return REAL_SUMMARIZE(*args, **kwargs)


REAL_SUMMARIZE = range_summary_contract.summarize_range


def private_refusals() -> list[type]:
    """This module's private exception classes, if any: the suite forges them without naming them."""
    return [
        value
        for name, value in vars(unit).items()
        if name.startswith("_")
        and isinstance(value, type)
        and issubclass(value, BaseException)
        and value.__module__ == unit.__name__
    ]


PUBLISHED_FAILURES = (
    SleepRangeFailure,
    RangeSummaryFailure,
    SummaryContractFailure,
    derive_sleep_summary.SleepSummaryFailure,
)
# A valid name each published failure class documents: only these are ever passed to its constructor.
DOCUMENTED_NAME = {
    SleepRangeFailure: INVALID,
    RangeSummaryFailure: "range-input-invalid",
    SummaryContractFailure: "summary-input-invalid",
    derive_sleep_summary.SleepSummaryFailure: "sleep-summary-input-invalid",
}


class Unbuildable(Exception):
    """A forged exception for an implementation-specific probe could not be built; its sub-case is skipped."""


def allocate(cls: type) -> BaseException:
    """Allocate through the first C-level `__new__` in the class's MRO, so no Python-level allocator or constructor
    of the class, or of any class it derives from, runs. This works for ValueError-, OSError-, and
    BaseException-based layouts."""
    for klass in cls.__mro__:
        new = klass.__dict__.get("__new__")
        if new is None or isinstance(new, (staticmethod, classmethod, types.FunctionType)):
            continue
        return new(cls)
    raise Unbuildable(cls.__name__)


def construct(cls: type, args: tuple) -> BaseException:
    """An instance of `cls` with exactly `args`, decided by what the class is, not by its ancestry.

    A documented published failure class, or a subclass this file defines of one, is built through its documented
    constructor with a valid documented name, and then given `args` through BaseException's own descriptor. Any
    other class (this module's private refusal, a subclass this file defines of one, a built-in base) is allocated
    through the first C-level `__new__` in its MRO, with no constructor, and given `args` the same way. The result
    is read back through the base descriptor, never through a property the class may define."""
    origin = next(klass for klass in cls.__mro__ if klass.__module__ != __name__)
    try:
        value = cls(DOCUMENTED_NAME[origin]) if origin in PUBLISHED_FAILURES else allocate(cls)
        BASE_ARGS.__set__(value, args)
    except Unbuildable:
        raise
    except Exception as error:
        raise Unbuildable(f"{cls.__name__}: {type(error).__name__}") from None
    if type(value) is not cls or BASE_ARGS.__get__(value, cls) != args:
        raise Unbuildable(cls.__name__)
    return value


def forged_exception(cls: type, name: str) -> BaseException:
    """An instance of `cls` carrying `name`, built before it is handed to an iterable or a stand-in."""
    return construct(cls, (name,))


def recording_exception(base: type, calls: list, *args) -> BaseException:
    """An exception whose every inspection hook records its call and raises: str, repr, attribute access, equality,
    hashing, and its args and __class__ properties. The unit may recognise it by exact type only."""

    def hook(name):
        def record(*ignored, **also_ignored):
            calls.append(name)
            raise ValueError(MARKER_TEXT)

        return record

    def attribute(self, name):
        calls.append("getattr " + name)
        raise ValueError(MARKER_TEXT)

    try:
        cls = type(
            f"Recording{base.__name__}",
            (base,),
            {
                "__str__": hook("str"),
                "__repr__": hook("repr"),
                "__eq__": hook("eq"),
                "__hash__": hook("hash"),
                "args": property(hook("args")),
                "__class__": property(hook("class")),
                "__getattribute__": attribute,
            },
        )
    except Exception as error:
        raise Unbuildable(f"a subclass of {base.__name__}: {type(error).__name__}") from None
    value = construct(cls, args)
    calls.clear()
    return value


def recording_value(calls: list):
    """A payload whose str, repr, equality, hash, and attribute access each record a call and raise."""

    def hook(name):
        def record(*ignored, **also_ignored):
            calls.append(name)
            raise ValueError(MARKER_TEXT)

        return record

    cls = type(
        "RecordingValue",
        (),
        {
            "__str__": hook("str"),
            "__repr__": hook("repr"),
            "__eq__": hook("eq"),
            "__hash__": hook("hash"),
            "__getattribute__": hook("getattr"),
        },
    )
    return object.__new__(cls)


# ---- Private names of the published modules (R7, Interface) ----

PACKAGE = "activity_tracker_portal"
OWN_MODULE = "compose_sleep_range"
# The Interface's declared dependencies: the only project modules this unit may import, besides itself.
DEPENDENCIES = ("range_summary_contract", "derive_sleep_summary", "summary_contract")
BUILTIN_NAMES = ("__import__", "getattr", "hasattr", "setattr", "delattr", "vars")
PACKAGE_ROOT = ("package",)
IMPORTLIB = ("importlib",)
IMPORT_MODULE = ("import_module",)
BUILTINS = ("builtins",)
BUILTIN_IMPORT = ("builtin", "__import__")
OWN = ("own",)
UNCERTAIN = ("uncertain",)
UNBOUND = ("unbound",)
DEFERRED = ("deferred",)


def private_name(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def private_path(path: str) -> bool:
    return any(private_name(part) for part in path.split(".") if part)


def module_value(full: str):
    """The value of a project module path: the package itself, this unit's own module, or another module."""
    if full == PACKAGE:
        return PACKAGE_ROOT
    if full.startswith(PACKAGE + "."):
        rest = full[len(PACKAGE) + 1 :]
        return OWN if rest == OWN_MODULE else ("module", rest)
    return None


def project_import_fault(full: str) -> str | None:
    """Why importing project module `full` is refused, or None when it is the package, this unit, or a declared
    dependency. Modules outside the package are not judged."""
    if not full.startswith(PACKAGE + "."):
        return None
    rest = full[len(PACKAGE) + 1 :]
    if rest == OWN_MODULE or rest in DEPENDENCIES:
        return None
    if private_path(rest):
        return "a private project module"
    return "an undeclared project module"


class _PrivateAccess:
    """A certainty-only reading of one module's source.

    A name is a certain alias of a project module, or a certain builtin, only if every binding of it, anywhere in the
    file and in any scope, binds that same thing. Then no scope or execution order can make it mean anything else.
    Any other binding of the name makes it uncertain, and nothing is said about it."""

    def __init__(self, source: str):
        self.tree = ast.parse(source)
        self.found: list[str] = []
        self.deferred: list[str] = []
        self.bindings: dict[str, list] = collections.defaultdict(list)
        self.collect()

    # -- Every binding of every name in the file, as Python binds them --

    def collect(self):
        simple: set[int] = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        simple.add(id(target))
                        self.bindings[target.id].append(("expression", node.value))
            elif (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and node.value is not None
            ):
                simple.add(id(node.target))
                self.bindings[node.target.id].append(("expression", node.value))
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    if alias.name == "*":
                        self.deferred.append(f"line {node.lineno}: star import")
                        continue
                    bound, value = self.import_value(node, alias)
                    self.bindings[bound].append(("value", value))
            elif isinstance(
                node,
                (
                    ast.FunctionDef,
                    ast.AsyncFunctionDef,
                    ast.ClassDef,
                    ast.TypeVar,
                    ast.ParamSpec,
                    ast.TypeVarTuple,
                ),
            ):
                # A def, async def, or class name, or a PEP 695 type parameter.
                self.bindings[node.name].append(("value", UNCERTAIN))
            elif isinstance(node, ast.arg):
                self.bindings[node.arg].append(("value", UNCERTAIN))
            elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
                self.bindings[node.name].append(("value", UNCERTAIN))
            elif isinstance(node, ast.MatchMapping) and node.rest:
                self.bindings[node.rest].append(("value", UNCERTAIN))
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                for name in node.names:
                    self.bindings[name].append(("value", UNCERTAIN))
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in ("exec", "eval")
            ):
                self.deferred.append(f"line {node.lineno}: {node.func.id}")
        # Every other Name in a store or delete position: targets reached through Tuple, List, and Starred, loop,
        # with, walrus, and comprehension targets, `del`, and `type` aliases. Attribute and subscript targets bind
        # no name, and the names inside them are loads.
        for node in ast.walk(self.tree):
            if (
                isinstance(node, ast.Name)
                and isinstance(node.ctx, (ast.Store, ast.Del))
                and id(node) not in simple
            ):
                self.bindings[node.id].append(("value", UNCERTAIN))

    def import_value(self, node, alias):
        """The value an import binds, recording prohibited static imports."""
        if isinstance(node, ast.Import):
            name = alias.name
            if name == PACKAGE or name.startswith(PACKAGE + "."):
                fault = project_import_fault(name)
                if fault:
                    self.found.append(f"line {node.lineno}: import of {fault}")
                if alias.asname is None:
                    return name.split(".")[0], PACKAGE_ROOT
                return alias.asname, module_value(name)
            if name == "importlib":
                return alias.asname or name, IMPORTLIB
            if name == "builtins":
                return alias.asname or name, BUILTINS
            return alias.asname or name.split(".")[0], UNCERTAIN
        bound = alias.asname or alias.name
        module = node.module or ""
        if node.level > 0 or module == PACKAGE or module.startswith(PACKAGE + "."):
            # Relative imports in this unit always resolve against the package activity_tracker_portal.
            full = (f"{PACKAGE}.{module}" if module else PACKAGE) if node.level > 0 else module
            fault = project_import_fault(full)
            if fault:
                self.found.append(f"line {node.lineno}: import from {fault}")
            if full == PACKAGE:
                target = f"{PACKAGE}.{alias.name}"
                fault = project_import_fault(target)
                if fault:
                    self.found.append(f"line {node.lineno}: import of {fault}")
                return bound, module_value(target)
            if module_value(full) != OWN and private_name(alias.name):
                self.found.append(f"line {node.lineno}: import of a private name")
            return bound, UNCERTAIN
        if module == "importlib" and alias.name == "import_module":
            return bound, IMPORT_MODULE
        if module == "builtins" and alias.name in BUILTIN_NAMES:
            return bound, ("builtin", alias.name)
        return bound, UNCERTAIN

    # -- What a name or expression certainly is --

    def certain(self, name, seen=frozenset()):
        if name in seen:
            return UNCERTAIN
        bindings = self.bindings.get(name)
        if not bindings:
            return ("builtin", name) if name in BUILTIN_NAMES else UNBOUND
        values = set()
        for kind, item in bindings:
            value = self.resolve(item, seen | {name}) if kind == "expression" else item
            values.add(value if value not in (None, UNBOUND) else UNCERTAIN)
        return values.pop() if len(values) == 1 else UNCERTAIN

    def resolve(self, expression, seen=frozenset()):
        if isinstance(expression, ast.Name):
            return self.certain(expression.id, seen)
        if isinstance(expression, ast.Attribute):
            base = self.resolve(expression.value, seen)
            if base == PACKAGE_ROOT:
                return module_value(f"{PACKAGE}.{expression.attr}")
            if base == IMPORTLIB and expression.attr == "import_module":
                return IMPORT_MODULE
            if base == BUILTINS and expression.attr in BUILTIN_NAMES:
                return ("builtin", expression.attr)
            return None
        if isinstance(expression, ast.Call):
            imported = self.dynamic_import(expression, seen)
            if imported is not None and imported is not DEFERRED:
                return imported[1]
        return None

    def builtin(self, expression, *names) -> bool:
        """Whether `expression` is certainly one of the named builtins."""
        value = self.resolve(expression)
        return value is not None and value[0:1] == ("builtin",) and value[1] in names

    def sometimes_module(self, expression) -> bool:
        """Whether some binding of an uncertain name binds a project module."""
        if not isinstance(expression, ast.Name):
            return False
        for kind, item in self.bindings.get(expression.id, ()):
            value = self.resolve(item, frozenset({expression.id})) if kind == "expression" else item
            if value is not None and value[0:1] == ("module",):
                return True
        return False

    def is_dependency(self, expression):
        value = self.resolve(expression)
        return value is not None and value[0:1] == ("module",)

    # -- Dynamic imports, read only when every argument that matters is a fully literal shape --

    @staticmethod
    def argument(call, index, keyword):
        if any(isinstance(item, ast.Starred) for item in call.args) or any(
            k.arg is None for k in call.keywords
        ):
            return DEFERRED
        if len(call.args) > index:
            return call.args[index]
        for item in call.keywords:
            if item.arg == keyword:
                return item.value
        return None

    @staticmethod
    def text(expression):
        """A literal string, None when absent, or DEFERRED when not a literal string."""
        if expression is None:
            return None
        if isinstance(expression, ast.Constant) and isinstance(expression.value, str):
            return expression.value
        return DEFERRED

    @staticmethod
    def literal_names(expression):
        """A literal fromlist: a tuple, list, or set display of strings, None, or absent; else DEFERRED."""
        if expression is None or (
            isinstance(expression, ast.Constant) and expression.value is None
        ):
            return ()
        if isinstance(expression, (ast.Tuple, ast.List, ast.Set)) and all(
            isinstance(item, ast.Constant) and isinstance(item.value, str)
            for item in expression.elts
        ):
            return tuple(item.value for item in expression.elts)
        return DEFERRED

    @staticmethod
    def literal_package(expression):
        """The `__package__` of a globals argument that is a dict display of literal keys and values, with no
        unpacking; else DEFERRED."""
        if not isinstance(expression, ast.Dict):
            return DEFERRED
        package = DEFERRED
        for key, value in zip(expression.keys, expression.values, strict=False):
            if not isinstance(key, ast.Constant) or not isinstance(value, ast.Constant):
                return DEFERRED
            if key.value == "__package__":
                package = value.value if isinstance(value.value, str) else DEFERRED
        return package

    @staticmethod
    def anchored(name, package, level):
        """`name` resolved `level` packages up from `package`, as the import system does; None if out of range."""
        parts = package.split(".")
        if level > len(parts):
            return None
        base = parts[: len(parts) - level + 1]
        return ".".join(base + ([name] if name else []))

    def dynamic_import(self, call, seen=frozenset()):
        """For a call of import_module or __import__: DEFERRED when an argument that matters is not a fully literal
        shape, else (imported module path, returned value, fromlist entries). None when the call is neither."""
        function = self.resolve(call.func, seen)
        if function == IMPORT_MODULE:
            name = self.text(self.argument(call, 0, "name"))
            if name is DEFERRED or name is None:
                return DEFERRED
            if name.startswith("."):
                package = self.text(self.argument(call, 1, "package"))
                if package is DEFERRED or package is None:
                    return DEFERRED
                level = len(name) - len(name.lstrip("."))
                full = self.anchored(name.lstrip("."), package, level)
                if full is None:
                    return ("", None, ())
            else:
                full = name
            return (full, module_value(full), ())
        if function == BUILTIN_IMPORT:
            name = self.text(self.argument(call, 0, "name"))
            level_node = self.argument(call, 4, "level")
            fromlist = self.literal_names(self.argument(call, 3, "fromlist"))
            if name is DEFERRED or name is None or level_node is DEFERRED or fromlist is DEFERRED:
                return DEFERRED
            if level_node is None:
                level = 0
            elif (
                isinstance(level_node, ast.Constant)
                and type(level_node.value) is int
                and level_node.value >= 0
            ):
                level = level_node.value
            else:
                return DEFERRED
            if level:
                package = self.literal_package(self.argument(call, 1, "globals"))
                if package is DEFERRED:
                    return DEFERRED
                full = self.anchored(name, package, level)
                if full is None:
                    return ("", None, fromlist)
                first = self.anchored(name.split(".")[0], package, level) if name else full
            else:
                full = name
                first = name.split(".")[0]
            returned = module_value(full) if fromlist else module_value(first)
            return (full, returned, fromlist)
        return None

    # -- Prohibited accesses --

    @staticmethod
    def private_key(expression) -> bool:
        return (
            isinstance(expression, ast.Constant)
            and isinstance(expression.value, str)
            and private_name(expression.value)
        )

    def namespace_of_dependency(self, expression) -> bool:
        """`vars(N)` or `N.__dict__` for a certain dependency module N, with `vars` a certain builtin."""
        if isinstance(expression, ast.Attribute) and expression.attr == "__dict__":
            return self.is_dependency(expression.value)
        if (
            isinstance(expression, ast.Call)
            and self.builtin(expression.func, "vars")
            and len(expression.args) == 1
        ):
            return self.is_dependency(expression.args[0])
        return False

    def check(self) -> list[str]:
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Attribute):
                base = self.resolve(node.value)
                if base is not None and base[0:1] == ("module",) and private_name(node.attr):
                    self.found.append(f"line {node.lineno}: private attribute of a package module")
                elif base == PACKAGE_ROOT and private_name(node.attr) and node.attr != OWN_MODULE:
                    self.found.append(f"line {node.lineno}: private module of the package")
                elif (
                    base == UNCERTAIN
                    and private_name(node.attr)
                    and self.sometimes_module(node.value)
                ):
                    self.deferred.append(
                        f"line {node.lineno}: private attribute of an uncertain name"
                    )
            elif isinstance(node, ast.Subscript):
                if self.namespace_of_dependency(node.value) and self.private_key(node.slice):
                    self.found.append(
                        f"line {node.lineno}: private key of a package module's namespace"
                    )
            elif isinstance(node, ast.Call):
                self.check_call(node)
        return self.found

    def check_call(self, node):
        function = node.func
        if (
            isinstance(function, ast.Attribute)
            and function.attr == "get"
            and self.namespace_of_dependency(function.value)
            and node.args
            and self.private_key(node.args[0])
        ):
            self.found.append(f"line {node.lineno}: private key of a package module's namespace")
            return
        if self.builtin(function, "getattr", "hasattr", "setattr", "delattr"):
            if (
                len(node.args) >= 2
                and self.is_dependency(node.args[0])
                and self.private_key(node.args[1])
            ):
                self.found.append(
                    f"line {node.lineno}: attribute builtin with a private name of a package module"
                )
            return
        if (
            isinstance(function, ast.Name)
            and function.id in BUILTIN_NAMES
            and self.resolve(function) == UNCERTAIN
            and len(node.args) >= 2
            and self.private_key(node.args[1])
        ):
            self.deferred.append(f"line {node.lineno}: {function.id} is not certainly the builtin")
        imported = self.dynamic_import(node)
        if imported is DEFERRED:
            self.deferred.append(f"line {node.lineno}: dynamic import with a non-literal argument")
        elif imported is not None:
            full, _, fromlist = imported
            fault = project_import_fault(full)
            if fault:
                self.found.append(f"line {node.lineno}: dynamic import of {fault}")
            elif full == PACKAGE:
                # Each entry of a literal fromlist on the package is an import of that submodule.
                for entry in fromlist:
                    fault = project_import_fault(f"{PACKAGE}.{entry}")
                    if fault:
                        self.found.append(f"line {node.lineno}: fromlist import of {fault}")
            elif module_value(full) not in (None, OWN) and any(
                private_name(entry) for entry in fromlist
            ):
                self.found.append(f"line {node.lineno}: dynamic import of a private name")


def private_access(source: str) -> list[str]:
    """Each place where `source` certainly reaches a private name of another project module, or imports a project
    module the Interface does not declare.

    A name is certain only if every binding of it in the file, in any scope, binds the same module or builtin: an
    import, a simple assignment of a certain alias, of the fully qualified `activity_tracker_portal.<module>`, of a
    literal `import_module` or `__import__` call, or of a certain builtin. `__import__`, `getattr`, `hasattr`,
    `setattr`, `delattr`, and `vars` are certain builtins when the file never binds them, or binds them only through
    `builtins` or simple assignments of certain builtins. Any other binding makes the name uncertain, and nothing is
    said about it. Refused: `N._x` for a certain module N and the fully qualified form; the attribute builtins of N
    with a literal private name; `vars(N)` or `N.__dict__` with a literal private key; imports of private names, and
    imports, static or literal dynamic (including each `fromlist` entry naming a package submodule), of any project
    module other than this unit and its declared dependencies. Dynamic imports are read only when every argument
    that matters is a fully literal shape. Uncertain names, non-literal or unpacked arguments, star imports, and
    `exec` or `eval` are left to implementation review."""
    return _PrivateAccess(source).check()


def deferred_access(source: str) -> list[str]:
    reader = _PrivateAccess(source)
    reader.check()
    return reader.deferred


# ---- Generated ranges ----


def generated_range(seed: int):
    """A period and (fixture, publication) pairs: random states, conditions, absences, and collisions."""
    rng = random.Random(SEED + seed)
    length = rng.choice((1, 2, 5, 7, 12, 31))
    last = DAY + timedelta(days=rng.randrange(0, 40))
    period = custom(last - timedelta(days=length - 1), last)
    record = [1 + 1000 * seed]

    def new_id() -> int:
        record[0] += rng.choice((1, 1, 2, 7))
        return record[0]

    plan: list[list[Any]] = []
    for day in dates_of(period):
        if rng.random() < 0.25:
            continue
        state = rng.choice(
            ("measured", "measured", "measured", "partial", "partial") + NO_VALUE_STATES
        )
        sessions = []
        if state in VALUED:
            for _ in range(rng.choice((1, 1, 2, 3, 5))):
                start = (
                    D.at(day, -3)
                    + rng.randrange(0, 8 * 60) * MIN
                    + rng.choice((0, 1, 250_000_000, 123_456_789))
                )
                end = start + rng.choice((20 * MIN, 2 * HOUR, 5 * HOUR + 7, 7 * HOUR, 9 * HOUR + 1))
                sessions.append(simple(new_id(), start, end, *D.generated_stages(rng, start, end)))
        plan.append([day, state, sessions])
    valued = [item for item in plan if item[1] in VALUED]
    for _ in range(rng.choice((0, 0, 1, 2, 3))):
        if len(valued) < 2:
            break
        first, second = rng.sample(valued, 2)
        source = rng.choice(first[2])
        roll = rng.random()
        if any(item.record_id == source.record_id for item in second[2]):
            continue  # a record is listed at most once on one date
        if roll < 0.3:
            second[2].append(source)  # the same session listed on another date
        elif roll < 0.55:
            offset = rng.randrange(0, source.end - source.start)
            second[2].append(
                simple(
                    new_id(),
                    source.start + offset,
                    source.start + offset + 30 * MIN,
                    (source.start + offset, source.start + offset + 30 * MIN, 4),
                )
            )
        elif roll < 0.75:
            day = second[0]
            second[2].append(
                simple(
                    source.record_id,
                    D.at(day, 11),
                    D.at(day, 12),
                    (D.at(day, 11), D.at(day, 12), 1),
                )
            )
        else:
            second[2].append(
                simple(new_id(), source.end, source.end + 20 * MIN)
            )  # touching, never colliding
    entries = []
    for day, state, sessions in plan:
        processor = rng.choice((PROCESSOR, PROCESSOR, "interpret-sleep-session@2"))
        policy = rng.choice(("none", "none", MARKER_POLICY))
        if state in VALUED:
            extra = (
                ()
                if state == "measured"
                else tuple(
                    rng.sample(
                        ("unresolved", "in-conflict", "policy-pending", "failed", "quarantined"),
                        rng.choice((1, 1, 2)),
                    )
                )
            )
            fixture = built(day, sessions, extra, processor=processor, policy=policy)
        else:
            fixture = no_value(day, state, processor=processor)
        publication = rng.sample(PUBLICATION_NAMES, rng.choice((0, 0, 0, 1, 2, 3)))
        if publication and rng.random() < 0.3:
            publication = publication + publication[:1]
        entries.append((fixture, publication))
    return period, entries


# ---- Real derived histories (R7, R9) ----

REAL_SEEDS = range(120)
REAL_DATES = D.GENERATED_DATES  # DAY - 3 .. DAY + 3
REAL_CACHE: dict = {}


def real_history(seed: int):
    """The derive pack's generated history for `seed`, derived on every one of its dates."""
    if seed not in REAL_CACHE:
        nights = D.generated_nights(seed)
        policies = D.generated_policies(seed)
        fixtures = []
        for local_date in REAL_DATES:
            if D.model(local_date, nights, policies).failure is not None:
                continue
            fixtures.append(derived(local_date, nights, policies))
        REAL_CACHE[seed] = fixtures
    return REAL_CACHE[seed]


# ---- Scenario shared by the determinism and purity tests (R2) ----


def night_on(day: date, record_id: int, *, hour: int = -2, hours: int = 8, codes=(4, 1, 5)) -> Any:
    start = D.at(day, hour)
    step = hours * HOUR // (len(codes) + 1)
    stages = tuple((start + k * step, start + (k + 1) * step, code) for k, code in enumerate(codes))
    return simple(record_id, start, start + hours * HOUR, *stages)


@functools.cache
def scenario_inputs() -> dict:
    first = DAY - 3 * ONE
    period = custom(first, DAY + 3 * ONE)
    stale = night_on(DAY + ONE, 31, hour=-3)
    entries = [
        (derived(first, [D.night(1, first), D.night(2, first, shift=40 * MIN)]), ()),
        (
            derived(
                first + ONE,
                [D.night(3, first + ONE), D.standing(D.night(4, first + ONE), "quarantined")],
            ),
            ["refresh-failed", "conflicted", "refresh-failed"],
        ),
        (derived(first + 2 * ONE, []), ()),
        (derived(DAY, [D.night(5)]), ()),
        (derived(DAY + ONE, [stale]), ()),
        (built(DAY + 2 * ONE, [dataclasses.replace(stale, record_id=32)]), ("superseded",)),
        (no_value(DAY + 3 * ONE, "policy-pending"), ()),
    ]
    good = range_days(entries)
    fixture = entries[3][0]
    bad_body = forged(fixture.summary, known(fixture.summary.body_bytes).replace(b",", b", ", 1))
    return {
        "period": period,
        "days": tuple(good),
        # Factories, so each use gets a fresh one-shot iterable.
        "variants": [
            lambda: list(good),
            lambda: (day for day in good),
            lambda: iter(good),
            lambda: [RangeDay(day.summary, frozenset(day.publication_conditions)) for day in good],
            lambda: [
                RangeDay(
                    dataclasses.replace(day.summary),
                    tuple(reversed(cast(list[str], day.publication_conditions))),
                )
                for day in good
            ],
        ],
        "week": preset_period(7, DAY + 3 * ONE),
        "failing": [
            (period, ""),
            (period, [RangeDay(fixture.summary, "refresh-failed")]),
            (period, list(reversed(good))),
            (period, [RangeDay(forged(fixture.summary, derivation_version=DERIVE_V2), [])]),
            (period, [RangeDay(bad_body, [])]),
            (
                period,
                [
                    RangeDay(
                        forged(no_value(DAY, "missing").summary, fixture.summary.body_bytes), []
                    )
                ],
            ),
            (custom(DAY, DAY - ONE), []),
        ],
    }


def figures_list(figures):
    if figures is None:
        return None
    return [getattr(figures, name) for name in FIGURE_FIELDS[:-1]] + [
        [list(pair) for pair in figures.stage_ns]
    ]


def plain(value):
    """A published value as JSON-ready data, through its public fields only, never its repr."""
    if dataclasses.is_dataclass(value):
        return [[item.name, plain(getattr(value, item.name))] for item in dataclasses.fields(value)]
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (tuple, list)):
        return [plain(item) for item in value]
    return value


def rendered(result: SleepRange) -> list:
    return [
        repr(result),
        plain(result.range_summary),
        result.composition_version,
        result.complete,
        [
            [
                day.local_date.isoformat(),
                day.primary_state,
                list(day.evidence_conditions),
                list(day.publication_conditions),
                figures_list(day.figures),
            ]
            for day in result.days
        ],
        figures_list(result.total),
    ]


def scenario_text(inputs: dict | None = None) -> str:
    """Every scenario call's result, or its failure's arguments, rendered as text."""
    inputs = scenario_inputs() if inputs is None else inputs
    out = []
    out.append(rendered(compose_sleep_range(period=inputs["period"], days=inputs["days"])))
    for variant in inputs["variants"]:
        out.append(rendered(compose_sleep_range(period=inputs["period"], days=variant())))
    out.append(rendered(compose_sleep_range(period=inputs["week"], days=inputs["days"][3:])))
    out.append(rendered(compose_sleep_range(period=inputs["week"], days=())))
    calls = [(period, days, None) for period, days in inputs["failing"]]
    calls.append((inputs["period"], inputs["days"], ValueError(MARKER_TEXT)))
    for period, days, raised in calls:
        real = range_summary_contract.summarize_range
        if raised is not None:
            cast(Any, range_summary_contract).summarize_range = Recorder(raised=raised)
        try:
            compose_sleep_range(period=period, days=days)
            out.append("no failure")
        except SleepRangeFailure as failure:
            out.append(list(failure.args))
        finally:
            range_summary_contract.summarize_range = real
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


# ---- Health-data-free failures (R14) ----


def marker_session(record_id: int = MARKER_RECORD, day: date = MARKER_DAY):
    start = D.at(day, -2, 0, 26, MARKER_FRACTION)
    return simple(
        record_id,
        start,
        D.at(day, 6, 30),
        (start, D.at(day, 2), 4),
        (D.at(day, 2), D.at(day, 3, 0, 0, MARKER_FRACTION), 1),
    )


MARKER_POSITIONS = (
    DeliveryPosition(
        MARKER_INSTALLATION,
        MARKER_SEQUENCE,
        datetime(2026, 3, 14, 7, tzinfo=UTC),
        datetime(2026, 3, 14, 7, 0, 3, tzinfo=UTC),
    ),
)


@functools.cache
def marker_fixtures() -> tuple:
    return (
        built(
            MARKER_DAY - 2 * ONE,
            [marker_session(MARKER_RECORD + 2, MARKER_DAY - 2 * ONE)],
            ("quarantined",),
            positions=MARKER_POSITIONS,
            policy=MARKER_POLICY,
        ),
        no_value(MARKER_DAY - ONE, "quarantined", positions=MARKER_POSITIONS),
        built(MARKER_DAY, [marker_session()], positions=MARKER_POSITIONS, policy=MARKER_POLICY),
    )


def marker_texts() -> tuple[str, ...]:
    texts = {
        MARKER_INSTALLATION,
        str(MARKER_SEQUENCE),
        str(MARKER_FRACTION),
        MARKER_DAY.isoformat(),
        "2026, 3, 14",
        "2026, 3, 13",
        "2026, 3, 12",
        "synthetic-policy-marker",
        MARKER_TEXT,
    }
    texts.update(str(MARKER_RECORD + k) for k in range(4))
    return tuple(sorted(texts))


def marker_arguments(days=None, period=None) -> dict:
    fixtures = marker_fixtures()
    given = [
        RangeDay(fixture.summary, ["refresh-failed"] if k == 2 else [])
        for k, fixture in enumerate(fixtures)
    ]
    return {
        "period": period if period is not None else custom(MARKER_DAY - 6 * ONE, MARKER_DAY),
        "days": given if days is None else days,
    }


class RaisingIterable:
    """`days` that raises from `__iter__` or `__next__`: a prebuilt exception, or one a factory makes. It keeps the
    object it raised, so a test can check that this exact object, not an error made while building it, was raised."""

    def __init__(self, exception, stage: str = "next"):
        self.exception = exception
        self.stage = stage
        self.raised = None

    def _raise(self):
        value = self.exception if isinstance(self.exception, BaseException) else self.exception()
        self.raised = value
        raise value

    def __iter__(self):
        if self.stage == "iter":
            self._raise()
        return self

    def __next__(self):
        self._raise()


class NamedFailure(str):
    """A failure-name lookalike that also carries caller data."""

    marker: str


def failure_cases() -> list[tuple[str, dict, str, object]]:
    """(name, arguments, expected failure, stand-in or None) over marker inputs, one fault each."""
    base = marker_arguments()
    days = base["days"]
    marked = days[2].summary
    other = dataclasses.replace(marked)
    other_header = marked.header
    body = marked.body_bytes
    unsupported = forged(marked, derivation_version=DERIVE_V2)
    bad_body = body_dict([marker_session()])
    bad_body["totals"]["awake_ns"], bad_body["totals"]["asleep_ns"] = (
        bad_body["totals"]["asleep_ns"],
        bad_body["totals"]["awake_ns"],
    )
    for session in bad_body["sessions"]:
        session["awake_ns"], session["asleep_ns"] = session["asleep_ns"], session["awake_ns"]
    stray = forged(days[1].summary, body)

    def replace_day(index, day):
        return days[:index] + [day] + days[index + 1 :]

    steps = summary_contract.build_summary(
        measure="daily-steps",
        record_type="steps",
        local_date=MARKER_DAY - 3 * ONE,
        derivation_version="derive-daily-steps@1",
        processor_version="interpret-steps@1",
        source_selection_policy=None,
        evidence=(),
        reported_conditions=(),
        positions=MARKER_POSITIONS,
        body=None,
    )
    cases = [
        ("days as text", dict(base, days=MARKER_TEXT), INVALID, None),
        ("bare day", dict(base, days=days[2]), INVALID, None),
        ("days as a mapping", dict(base, days={MARKER_TEXT: days[2]}), INVALID, None),
        (
            "tuple element",
            dict(base, days=replace_day(2, (marked, ["refresh-failed"]))),
            INVALID,
            None,
        ),
        (
            "conditions as text",
            dict(base, days=replace_day(2, RangeDay(marked, "refresh-failed"))),
            INVALID,
            None,
        ),
        (
            "non-text condition",
            dict(base, days=replace_day(2, RangeDay(marked, cast(Any, [MARKER_RECORD])))),
            INVALID,
            None,
        ),
        (
            "bytearray header",
            dict(
                base,
                days=replace_day(
                    2,
                    RangeDay(
                        dataclasses.replace(marked, header_bytes=bytearray(marked.header_bytes)), []
                    ),
                ),
            ),
            INVALID,
            None,
        ),
        (
            "datetime local date",
            dict(
                base,
                days=replace_day(
                    2, RangeDay(forged(marked, local_date=datetime(2026, 3, 14, 6)), [])
                ),
            ),
            INVALID,
            None,
        ),
        (
            "non-UTC position",
            dict(
                base,
                days=replace_day(
                    2,
                    RangeDay(
                        forged(
                            marked,
                            watermark=DataWatermark(
                                (
                                    dataclasses.replace(
                                        MARKER_POSITIONS[0],
                                        receipt_time=datetime(
                                            2026, 3, 14, 8, tzinfo=timezone(timedelta(hours=1))
                                        ),
                                    ),
                                ),
                                other_header.watermark.evidence_set_sha256,
                            ),
                        ),
                        [],
                    ),
                ),
            ),
            INVALID,
            None,
        ),
        ("period as a tuple", dict(base, period=("custom", MARKER_DAY, MARKER_DAY)), INVALID, None),
        (
            "caller raises",
            dict(base, days=RaisingIterable(lambda: ValueError(MARKER_TEXT, marked))),
            INVALID,
            None,
        ),
        (
            "day after the period",
            dict(base, period=custom(MARKER_DAY - 6 * ONE, MARKER_DAY - ONE)),
            INVALID,
            None,
        ),
        (
            "unknown condition",
            dict(base, days=replace_day(2, RangeDay(marked, [MARKER_TEXT]))),
            INVALID,
            None,
        ),
        ("days out of order", dict(base, days=list(reversed(days))), INVALID, None),
        ("another measure", dict(base, days=[RangeDay(steps, [])] + days), INVALID, None),
        (
            "unsupported derivation",
            dict(base, days=replace_day(2, RangeDay(unsupported, []))),
            UNSUPPORTED,
            None,
        ),
        (
            "non-canonical body",
            dict(
                base,
                days=replace_day(2, RangeDay(forged(marked, body.replace(b",", b", ", 1)), [])),
            ),
            INVALID,
            None,
        ),
        (
            "digest mismatch",
            dict(
                base,
                days=replace_day(
                    2, RangeDay(forged(marked, body, body_sha256=sha(body + b" ")), [])
                ),
            ),
            INVALID,
            None,
        ),
        (
            "class identities",
            dict(base, days=replace_day(2, RangeDay(forged(marked, encoded(bad_body)), []))),
            INVALID,
            None,
        ),
        ("stray body", dict(base, days=replace_day(1, RangeDay(stray, []))), INVALID, None),
        (
            "contributing count",
            dict(
                base,
                days=replace_day(
                    2, RangeDay(forged(marked, coverage=Coverage(2, 0, 0, 0, 0, 0)), [])
                ),
            ),
            INVALID,
            None,
        ),
        ("dependency raises", base, VIOLATED, Recorder(raised=ValueError(MARKER_TEXT, other))),
        ("dependency returns another type", base, VIOLATED, Recorder(returned={"days": days})),
    ]
    return cases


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
        value, (str, bytes, int, float, complex, type, types.ModuleType)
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
        out += [getattr(value, f.name) for f in dataclasses.fields(value)]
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
    """Whether `value` is, or holds through the referents above, one of the forbidden objects."""
    if id(value) in forbidden:
        return True
    if depth > 16 or id(value) in seen:
        return False
    seen.add(id(value))
    return any(held(item, forbidden, seen, depth + 1) for item in referents(value))


VOCABULARY = frozenset(
    STATE_NAMES
    + PUBLICATION_NAMES
    + (
        DERIVE_V1,
        DERIVE_V2,
        PROCESSOR,
        "summary-contract@1",
        "sleep-summary",
        "sleep-session",
        "custom",
    )
)


def input_objects(arguments: dict, extra=()) -> set[int]:
    """Identities of the arguments and everything they hold that is caller data, not shared vocabulary.

    Vocabulary strings, empty containers, small integers, None, and booleans are left out: equal module literals
    and singletons may be the same objects. Only exact built-in types are measured or opened, so a hostile
    subclass's hooks never run here."""
    objects: list = []

    def add(*values):
        for value in values:
            kind = type(value)
            if value is None or kind is bool or (kind is int and abs(value) <= 256):
                continue
            if kind is str and value in VOCABULARY:
                continue
            if kind in (tuple, list, set, frozenset, dict, str, bytes) and len(value) == 0:
                continue
            objects.append(value)

    def items(value) -> list:
        return list(value) if type(value) in (list, tuple, set, frozenset) else []

    def summary(value):
        add(value)
        if type(value) is not HealthSummary:
            return
        add(value.header_bytes, value.evidence_bytes, value.body_bytes, value.summary_sha256)
        header = value.header
        add(header)
        if type(header) is not SummaryHeader:
            return
        add(
            header.local_date,
            header.coverage,
            header.watermark,
            header.fallback_timezone_identities,
            header.evidence_conditions,
            header.body_sha256,
            header.source_selection_policy,
            *items(header.fallback_timezone_identities),
            *items(header.evidence_conditions),
        )
        if type(header.coverage) is Coverage:
            add(*(getattr(header.coverage, item.name) for item in dataclasses.fields(Coverage)))
        watermark = header.watermark
        if type(watermark) is DataWatermark:
            add(watermark.positions, watermark.evidence_set_sha256)
            for position in items(watermark.positions):
                add(position)
                if type(position) is DeliveryPosition:
                    add(
                        position.installation_id,
                        position.sequence,
                        position.receipt_time,
                        position.processed_at,
                    )

    for value in [*arguments.values(), *extra]:
        add(value)
        if type(value) is RangePeriod:
            add(value.kind, value.first_date, value.last_date)
        for element in items(value) or [value]:
            add(element)
            if type(element) is RangeDay:
                add(element.publication_conditions, *items(element.publication_conditions))
                summary(element.summary)
            elif type(element) is HealthSummary:
                summary(element)
            else:
                for item in items(element):
                    add(item)
                    if type(item) is HealthSummary:
                        summary(item)
    return {id(item) for item in objects}


# ---- Checks ----


class Checks(unittest.TestCase):
    maxDiff = None

    def assert_figure_types(self, figures) -> None:
        self.assertIs(type(figures), SleepFigures)
        for name in FIGURE_FIELDS[:-1]:
            self.assertIs(type(getattr(figures, name)), int, name)
        self.assertIs(type(figures.stage_ns), tuple)
        self.assertEqual(len(figures.stage_ns), 8)
        for code, pair in zip(STAGE_CODES, figures.stage_ns, strict=False):
            self.assertIs(type(pair), tuple)
            self.assertEqual(len(pair), 2)
            self.assertIs(type(pair[0]), int)
            self.assertIs(type(pair[1]), int)
            self.assertEqual(pair[0], code)

    def assert_result_types(self, result) -> None:
        self.assertIs(type(result), SleepRange)
        self.assertIs(type(result.composition_version), str)
        self.assertEqual(result.composition_version, V1)
        self.assertIs(type(result.range_summary), RangeSummary)
        self.assertIs(type(result.days), tuple)
        self.assertIs(type(result.complete), bool)
        for day in result.days:
            self.assertIs(type(day), SleepDay)
            self.assertIs(type(day.local_date), date)
            self.assertIs(type(day.primary_state), str)
            for name in ("evidence_conditions", "publication_conditions"):
                conditions = getattr(day, name)
                self.assertIs(type(conditions), tuple, name)
                for condition in conditions:
                    self.assertIs(type(condition), str)
            if day.figures is not None:
                self.assert_figure_types(day.figures)
        if result.total is not None:
            self.assert_figure_types(result.total)

    def compose(self, period, days):
        return compose_sleep_range(period=period, days=days)

    def composed(self, period: RangePeriod, entries, days=None) -> SleepRange:
        """Compose the entries' days and compare every field with the model."""
        result = self.compose(period, range_days(entries) if days is None else days)
        self.assert_result_types(result)
        expected = expected_range(period, entries)
        self.assertEqual(result.range_summary, expected.range_summary)
        self.assertEqual(
            [(d.local_date, d.primary_state, d.figures is None) for d in result.days],
            [(d.local_date, d.primary_state, d.figures is None) for d in expected.days],
        )
        self.assertEqual(result, expected)
        return result

    def refused(self, failure: str, period, days) -> SleepRangeFailure:
        with self.assertRaises(SleepRangeFailure) as caught:
            self.compose(period, days)
        self.assertIs(type(caught.exception), SleepRangeFailure)
        self.assertEqual(caught.exception.args, (failure,))
        self.assertEqual(caught.exception.failure, failure)
        self.assertIs(caught.exception.failure, FAILURES[FAILURES.index(failure)])
        return caught.exception

    def body_refused(self, summary: HealthSummary, label: str = "") -> None:
        """A malformed body on a valued day among good days refuses the whole range."""
        neighbour = built(
            summary.header.local_date + ONE, [night_on(summary.header.local_date + ONE, 77)]
        )
        missing = no_value(summary.header.local_date - ONE, "missing")
        with self.subTest(label):
            self.refused(
                INVALID,
                custom(summary.header.local_date - ONE, summary.header.local_date + ONE),
                [
                    RangeDay(missing.summary, []),
                    RangeDay(summary, []),
                    RangeDay(neighbour.summary, []),
                ],
            )

    def body_read(self, summary: HealthSummary, label: str = "") -> SleepRange:
        with self.subTest(label, accepted=True):
            result = self.compose(
                custom(summary.header.local_date, summary.header.local_date),
                [RangeDay(summary, [])],
            )
            self.assert_result_types(result)
            self.assertIsNotNone(result.days[0].figures)
            return result

    def assert_marker_free(self, text: str) -> None:
        for marker in marker_texts():
            self.assertNotIn(marker, text)

    def captured(self, arguments: dict, stand_in=None) -> SleepRangeFailure:
        # assertRaises clears the traceback, so the failure is caught by hand while its traceback is attached.
        with summarize_replaced(stand_in) if stand_in is not None else contextlib.nullcontext():
            try:
                compose_sleep_range(**arguments)
            except SleepRangeFailure as failure:
                # A stand-in that raised a prepared object raised that very object.
                if (
                    isinstance(stand_in, Recorder)
                    and stand_in.calls
                    and stand_in.raised is not None
                    and type(stand_in.raised) is not type
                ):
                    self.assertIs(stand_in.fired, stand_in.raised)
                return failure
        self.fail("compose_sleep_range did not raise SleepRangeFailure")

    def check_failure(
        self, failure: SleepRangeFailure, arguments: dict, name: str, extra=()
    ) -> None:
        self.assertIs(type(failure), SleepRangeFailure)
        self.assertEqual((failure.args, failure.failure), ((name,), name))
        self.assertIs(failure.failure, FAILURES[FAILURES.index(name)])
        self.assertIs(failure.args[0], failure.failure)
        self.assertEqual(vars(failure), {"failure": name})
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
        forbidden = input_objects(arguments, extra)
        self.assertFalse(held(failure.args, forbidden, set()), "failure arguments")
        self.assertFalse(held(vars(failure), forbidden, set()), "failure attributes")
        # The caller's own frames hold its input; every frame after them belongs to the call.
        tb = failure.__traceback__
        while tb is not None and tb.tb_frame.f_code.co_filename == __file__:
            tb = tb.tb_next
        if tb is None:
            return
        rendered_tb = "".join(
            traceback.TracebackException(type(failure), failure, tb, capture_locals=True).format()
        )
        self.assert_marker_free(rendered_tb)
        while tb is not None:
            for local, value in tb.tb_frame.f_locals.items():
                self.assertFalse(
                    held(value, forbidden, set()), f"{tb.tb_frame.f_code.co_name}: {local}"
                )
            tb = tb.tb_next

    def check_three_ways(
        self, case: str, arguments: dict, name: str, stand_in=None, extra=()
    ) -> None:
        with self.subTest(case, caller="none"):
            self.check_failure(self.captured(arguments, stand_in), arguments, name, extra)
        with self.subTest(case, caller="handling ValueError"):
            try:
                raise ValueError(MARKER_TEXT, MARKER_RECORD, marker_fixtures())
            except ValueError:
                failure = self.captured(arguments, stand_in)
            self.check_failure(failure, arguments, name, extra)
        with self.subTest(case, caller="handling JSONDecodeError"):
            try:
                json.loads(
                    f'{{"installation": "{MARKER_INSTALLATION}", "record": {MARKER_RECORD},}}'
                )
            except json.JSONDecodeError:
                failure = self.captured(arguments, stand_in)
            self.check_failure(failure, arguments, name, extra)


# ---- R1 ----


class R1GovernedScopeContract(unittest.TestCase):
    def test_contract_shape_and_dependencies(self) -> None:
        self.assertEqual(
            (CONTRACT["contract_schema"], CONTRACT["scope"], CONTRACT["version"], CONTRACT["kind"]),
            (1, "compose-sleep-range", "1", "leaf"),
        )
        self.assertEqual(
            CONTRACT["dependencies"],
            [
                {"scope": "range-summary-contract", "version": "1"},
                {"scope": "derive-sleep-summary", "version": "1"},
                {"scope": "summary-contract", "version": "1"},
            ],
        )
        self.assertEqual(
            [(item["name"], item["outcome"]) for item in CONTRACT["named_failures"]],
            [
                ("sleep-range-input-invalid", "invariant-refusal"),
                ("sleep-range-derivation-unsupported", "refusal"),
                ("sleep-range-invariant-violated", "invariant-refusal"),
            ],
        )
        self.assertEqual(
            [item["name"] for item in CONTRACT["inputs"]],
            ["range_period", "daily_sleep_summaries", "publication_conditions"],
        )
        self.assertEqual({item["mode"] for item in CONTRACT["inputs"]}, {"pure"})
        self.assertEqual(CONTRACT["observable_effects"], [])
        oracle = CONTRACT["acceptance_oracle"]
        self.assertEqual(oracle["specification"], "packs/compose-sleep-range-1.spec.md")
        self.assertEqual(
            oracle["executable_tests"], {"python": "tests/acceptance/test_compose_sleep_range_1.py"}
        )
        self.assertEqual(oracle["runner"], "tests/acceptance/run_compose_sleep_range_1.sh")
        self.assertEqual(oracle["languages"], ["python"])

    def test_effects_declaration_is_empty(self) -> None:
        self.assertEqual(EFFECTS, {"effects_format": 1, "effects": []})

    def test_scope_map_row_does_not_contradict_contract(self) -> None:
        row = next(
            line for line in SCOPE_MAP.splitlines() if line.startswith("| `compose-sleep-range` |")
        )
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        self.assertEqual(cells[1], "leaf")
        self.assertEqual(
            set(re.findall(r"`([a-z0-9-]+)`", cells[-1])),
            {item["scope"] for item in CONTRACT["dependencies"]},
        )
        self.assertIn("without double-counting session time", cells[2])
        for text in (
            "awake or out-of-bed",
            "unclassified",
            "per-stage durations",
            "session count",
            "one entry per given day",
            "withheld",
            "no average or score",
        ):
            self.assertIn(text, cells[4])


# ---- R2 ----


class R2PureAndDeterministic(Checks):
    def test_same_input_gives_equal_results(self) -> None:
        inputs = scenario_inputs()
        first = self.compose(inputs["period"], inputs["days"])
        self.assert_result_types(first)
        self.assertEqual(self.compose(inputs["period"], inputs["days"]), first)
        for index, variant in enumerate(inputs["variants"]):
            with self.subTest(variant=index):
                self.assertEqual(self.compose(inputs["period"], variant()), first)
        # Other calls and failures in between share no state with later calls.
        self.refused(INVALID, inputs["period"], list(reversed(inputs["days"])))
        self.compose(inputs["week"], inputs["days"][3:])
        self.assertEqual(self.compose(inputs["period"], list(inputs["days"])), first)
        stdout, _ = run_python(
            "import test_compose_sleep_range_1 as t; print(t.scenario_text())", {}
        )
        self.assertEqual(stdout.strip().splitlines()[-1], scenario_text())

    def test_result_ignores_host_timezone_locale_and_hash_seed(self) -> None:
        expected = scenario_text()
        code = "import test_compose_sleep_range_1 as t; print(t.scenario_text())"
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

    def test_composition_reads_no_clock_or_io(self) -> None:
        scenario_text()
        code = r"""
import json, os, sys, time, logging, zoneinfo
# Modules an implementation commonly needs are imported first, and the published modules this unit uses.
import hashlib, re, decimal, fractions, dataclasses, typing, collections, functools, itertools, math, unicodedata
import copy, enum, struct, base64, datetime, string, operator, bisect, heapq, io, traceback, types, inspect
import contextlib, pathlib, sqlite3, shutil, importlib.resources, collections.abc, numbers, codecs, unittest
import locale, calendar, _strptime, json.decoder, json.encoder, json.scanner, binascii, textwrap, weakref, array
import ipaddress, random, signal, subprocess, statistics
import activity_tracker_portal.summary_contract
import activity_tracker_portal.range_summary_contract
import activity_tracker_portal.derive_sleep_summary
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
# Each clock guard records the read before it raises, so a failure boundary that turns every exception into a
# named failure cannot hide a clock read on a refusal path.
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
        # Only reads during the calls count, and a module's own top-level code may read while it is imported.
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
    # Whole-mapping reads: copying, views, comparison, dict(...) and {**m} (which use keys()) each record "*".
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
# os.getenvb are covered too. The guards are installed before the unit is imported, so a mapping the unit binds
# at import (for example `from os import environb`) is a guarded one as well.
original = os.environ
os.environ = Environ(original)
original_bytes = os.environb if os.supports_bytes_environ else None
if original_bytes is not None:
    os.environb = Environ(original_bytes)
import activity_tracker_portal.compose_sleep_range as module
import test_compose_sleep_range_1 as t
# The scenario's daily summaries are derived and built by the published units before the calls are watched.
inputs = t.scenario_inputs()
phase[0] = "calls"
try:
    first = t.scenario_text(inputs)
    second = t.scenario_text(inputs)
finally:
    phase[0] = "done"
    os.environ = original
    if original_bytes is not None:
        os.environb = original_bytes
print(json.dumps({"events": events, "clock": clocks, "environment": environment_reads, "logs": records,
                  "same": first == second}))
"""
        stdout, stderr = run_python(code, {"TZ": "Europe/London"})
        self.assertEqual(stderr, "")
        self.assertEqual(len(stdout.strip().splitlines()), 1, stdout)
        self.assertEqual(
            json.loads(stdout),
            {"events": [], "clock": [], "environment": [], "logs": [], "same": True},
        )

    def test_input_is_not_mutated(self) -> None:
        inputs = scenario_inputs()
        period = inputs["period"]
        days = [RangeDay(day.summary, list(day.publication_conditions)) for day in inputs["days"]]
        conditions = [day.publication_conditions for day in days]
        snapshot = (
            list(days),
            [list(item) for item in conditions],
            plain(period),
            [
                (
                    day.summary.header,
                    day.summary.header_bytes,
                    day.summary.evidence_bytes,
                    day.summary.body_bytes,
                    day.summary.summary_sha256,
                )
                for day in days
            ],
        )
        result = self.compose(period, days)
        self.assertEqual(
            (
                days,
                [list(item) for item in conditions],
                plain(period),
                [
                    (
                        day.summary.header,
                        day.summary.header_bytes,
                        day.summary.evidence_bytes,
                        day.summary.body_bytes,
                        day.summary.summary_sha256,
                    )
                    for day in days
                ],
            ),
            snapshot,
        )
        self.assertTrue(all(a is b for a, b in zip(days, snapshot[0], strict=False)))
        self.assertTrue(
            all(
                day.publication_conditions is item
                for day, item in zip(days, conditions, strict=False)
            )
        )
        # The result holds none of the caller's mutable collections: changing them later changes nothing.
        before = rendered(result)
        for item in conditions:
            cast(list[str], item).append("superseded")
        days.reverse()
        self.assertEqual(rendered(result), before)
        for entry in result.days:
            self.assertFalse(any(entry.publication_conditions is item for item in conditions))

    def test_days_are_read_once(self) -> None:
        inputs = scenario_inputs()
        expected = self.compose(inputs["period"], list(inputs["days"]))

        class Counted:
            def __init__(self, items):
                self.items, self.iterations, self.steps = list(items), 0, 0

            def __iter__(self):
                self.iterations += 1
                return self

            def __next__(self):
                self.steps += 1
                if self.steps > len(self.items):
                    raise StopIteration
                return self.items[self.steps - 1]

        counted = Counted(inputs["days"])
        self.assertEqual(self.compose(inputs["period"], counted), expected)
        self.assertEqual((counted.iterations, counted.steps), (1, len(inputs["days"]) + 1))
        # A one-shot generator and an iterator are read once and give the same result.
        self.assertEqual(self.compose(inputs["period"], (day for day in inputs["days"])), expected)
        self.assertEqual(self.compose(inputs["period"], iter(inputs["days"])), expected)
        self.assertEqual(
            self.compose(inputs["period"], dict(enumerate(inputs["days"])).values()), expected
        )

    def test_values_are_frozen(self) -> None:
        stage = tuple((code, 0) for code in STAGE_CODES)
        figures = SleepFigures(1, 0, 10, 4, 3, 3, 3, 0, 0, stage)
        day = SleepDay(DAY, "measured", (), (), figures)
        summary = summarize_range(
            measure=MEASURE, record_type=RECORD_TYPE, period=custom(DAY, DAY), days=()
        )
        value = SleepRange(V1, summary, (day,), figures, False)
        expected_fields: dict[type, list[str]] = {
            SleepFigures: FIGURE_FIELDS,
            SleepDay: DAY_FIELDS,
            SleepRange: RANGE_FIELDS,
        }
        for item in (figures, day, value):
            with self.subTest(type(item).__name__):
                self.assertTrue(dataclasses.is_dataclass(item))
                self.assertTrue(type(item).__dataclass_params__.frozen)
                names = [field.name for field in dataclasses.fields(item)]
                self.assertEqual(names, expected_fields[type(item)])
                for name in names:
                    with self.assertRaises(dataclasses.FrozenInstanceError):
                        setattr(item, name, None)
        self.assertTrue(issubclass(SleepRangeFailure, Exception))
        for name in FAILURES:
            failure = SleepRangeFailure(name)
            self.assertEqual(
                (failure.args, failure.failure, vars(failure)), ((name,), name, {"failure": name})
            )


# ---- R3 ----


class R3Constants(unittest.TestCase):
    def test_constants_are_exact(self) -> None:
        self.assertEqual(COMPOSITION_VERSION, "compose-sleep-range@1")
        self.assertEqual((MEASURE, RECORD_TYPE), ("sleep-summary", "sleep-session"))
        self.assertEqual(SUPPORTED_DERIVATION_VERSIONS, ("derive-sleep-summary@1",))
        self.assertEqual(STAGE_CODES, (0, 1, 2, 3, 4, 5, 6, 7))
        self.assertEqual(
            (ASLEEP_CODES, AWAKE_CODES, UNCLASSIFIED_CODES), ((2, 4, 5, 6), (1, 3, 7), (0,))
        )
        self.assertEqual(
            FAILURES,
            (
                "sleep-range-input-invalid",
                "sleep-range-derivation-unsupported",
                "sleep-range-invariant-violated",
            ),
        )
        self.assertEqual(list(FAILURES), [item["name"] for item in CONTRACT["named_failures"]])
        for value in (COMPOSITION_VERSION, MEASURE, RECORD_TYPE):
            self.assertIs(type(value), str)
        for value in (
            SUPPORTED_DERIVATION_VERSIONS,
            STAGE_CODES,
            ASLEEP_CODES,
            AWAKE_CODES,
            UNCLASSIFIED_CODES,
            FAILURES,
        ):
            self.assertIs(type(value), tuple)
        for value in STAGE_CODES + ASLEEP_CODES + AWAKE_CODES + UNCLASSIFIED_CODES:
            self.assertIs(type(value), int)
        for value in SUPPORTED_DERIVATION_VERSIONS + FAILURES:
            self.assertIs(type(value), str)
        self.assertEqual(len(set(FAILURES)), 3)

    def test_constants_agree_with_derive_sleep_summary(self) -> None:
        self.assertEqual(MEASURE, derive_sleep_summary.MEASURE)
        self.assertEqual(RECORD_TYPE, derive_sleep_summary.RECORD_TYPE)
        self.assertEqual(SUPPORTED_DERIVATION_VERSIONS[0], derive_sleep_summary.DERIVATION_VERSION)
        self.assertIs(ASLEEP_CODES, derive_sleep_summary.ASLEEP_CODES)
        self.assertIs(AWAKE_CODES, derive_sleep_summary.AWAKE_CODES)
        self.assertIs(UNCLASSIFIED_CODES, derive_sleep_summary.UNCLASSIFIED_CODES)
        self.assertEqual(
            tuple(sorted(ASLEEP_CODES + AWAKE_CODES + UNCLASSIFIED_CODES)), STAGE_CODES
        )
        self.assertEqual(len(ASLEEP_CODES + AWAKE_CODES + UNCLASSIFIED_CODES), len(STAGE_CODES))
        self.assertIn(RECORD_TYPE, summary_contract.MEASURES[MEASURE])


# ---- R4 ----

MARKER_COUNT = 6_271_828
MARKER_NS = 314_159_265_358_979


class R4ResultValues(Checks):
    def test_sleep_range_fields_are_exact(self) -> None:
        for cls, names in (
            (SleepFigures, FIGURE_FIELDS),
            (SleepDay, DAY_FIELDS),
            (SleepRange, RANGE_FIELDS),
        ):
            with self.subTest(cls.__name__):
                self.assertTrue(dataclasses.is_dataclass(cls))
                self.assertTrue(cls.__dataclass_params__.frozen)
                self.assertEqual([item.name for item in dataclasses.fields(cls)], names)
        stage = tuple((code, code * 10) for code in STAGE_CODES)
        figures = SleepFigures(*range(1, 10), stage)
        self.assertEqual(dataclasses.astuple(figures)[:9], tuple(range(1, 10)))
        self.assertEqual(figures.stage_ns, stage)
        self.assertIs(type(SleepRangeFailure(INVALID)), SleepRangeFailure)
        # Every field is required: no default and no default factory, so a missing field is a TypeError.
        for cls in (SleepFigures, SleepDay, SleepRange):
            for item in dataclasses.fields(cls):
                self.assertIs(item.default, dataclasses.MISSING, f"{cls.__name__}.{item.name}")
                self.assertIs(
                    item.default_factory, dataclasses.MISSING, f"{cls.__name__}.{item.name}"
                )
            with self.assertRaises(TypeError):
                cast(Any, cls)()
        with self.assertRaises(TypeError):
            cast(Any, SleepDay)(DAY, "measured", (), ())
        # The operation is keyword-only, with exactly two parameters: anything else is the caller's TypeError,
        # raised before the unit runs, never a SleepRangeFailure.
        period = custom(DAY, DAY)
        loose = cast(Any, compose_sleep_range)  # each call below breaks the signature on purpose
        for call in (
            lambda: loose(period, ()),
            lambda: loose(period, days=()),
            lambda: loose(period=period),
            lambda: loose(days=()),
            lambda: loose(period=period, days=(), measure=MEASURE),
        ):
            with self.assertRaises(TypeError) as caught:
                call()
            self.assertIs(type(caught.exception), TypeError)

    def test_reprs_carry_no_dates_or_health_values(self) -> None:
        stage = tuple((code, MARKER_NS + code) for code in STAGE_CODES)
        figures = SleepFigures(
            MARKER_COUNT,
            MARKER_COUNT + 1,
            MARKER_NS,
            MARKER_NS + 11,
            MARKER_NS + 12,
            MARKER_NS + 13,
            MARKER_NS + 14,
            MARKER_NS + 15,
            MARKER_NS + 16,
            stage,
        )
        fixtures = marker_fixtures()
        period = custom(MARKER_DAY - 29 * ONE, MARKER_DAY)
        given = [
            RangeDay(fixture.summary, ["refresh-failed", "conflicted"]) for fixture in fixtures
        ]
        summary = summarize_range(
            measure=MEASURE, record_type=RECORD_TYPE, period=period, days=given
        )
        self.assertEqual(summary.date_count, 30)
        days = (
            SleepDay(
                MARKER_DAY - 2 * ONE,
                "partial",
                ("inferred-attribution", "source-conflict"),
                ("conflicted", "refresh-failed"),
                None,
            ),
            SleepDay(
                MARKER_DAY - ONE, "quarantined", ("classification-conflict",), ("superseded",), None
            ),
            SleepDay(
                MARKER_DAY, "measured", ("duplicate-grouped",), ("newer-evidence-pending",), figures
            ),
            SleepDay(MARKER_DAY + ONE, "partial", (MARKER_TEXT,), (MARKER_INSTALLATION,), None),
        )
        value = SleepRange(V1, summary, days, figures, False)
        texts = list(marker_texts()) + [
            str(MARKER_COUNT),
            str(MARKER_COUNT + 1),
            str(MARKER_NS),
            str(MARKER_NS + 11),
            str(MARKER_NS + 7),
            "partial",
            "measured",
            "quarantined",
            "refresh-failed",
            "conflicted",
            "superseded",
            "inferred-attribution",
            "source-conflict",
            "classification-conflict",
            "duplicate-grouped",
            "newer-evidence-pending",
            "2026-02-13",
            "2026, 2, 13",
            "2026, 3, 15",
            "b'",
            'b"',
            "T22:",
            "stage",
        ]
        for item in (figures, *days, value):
            with self.subTest(type(item).__name__):
                for text in (repr(item), str(item)):
                    self.assertIn(type(item).__name__, text)
                    for marker in texts:
                        self.assertNotIn(marker, text)
        # SleepRange shows its versions and counts: 30 dates, 4 entries, 2 valued days withheld.
        shown = repr(value)
        for text in (V1, MEASURE, RECORD_TYPE):
            self.assertIn(text, shown)
        for count in ("30", "4", "2"):
            self.assertRegex(shown, rf"(?<![0-9]){count}(?![0-9])")
        self.assertEqual(repr(SleepFigures(1, 2, 3, 4, 5, 6, 7, 8, 9, stage)), repr(figures))
        self.assertEqual(repr(days[0]), repr(days[2]))


# ---- R5 ----


class R5SharedRangeResult(Checks):
    def test_range_summary_is_summarize_ranges_result(self) -> None:
        inputs = scenario_inputs()
        result = self.compose(inputs["period"], list(inputs["days"]))
        self.assertEqual(
            result.range_summary,
            summarize_range(
                measure=MEASURE,
                record_type=RECORD_TYPE,
                period=inputs["period"],
                days=inputs["days"],
            ),
        )
        # Every period builder's periods are carried, including with no days.
        for period in (
            preset_period(7, DAY),
            preset_period(30, DAY),
            preset_period(90, DAY),
            last_year_period(DAY),
            calendar_year_period(2025, DAY),
            calendar_month_period(2026, 1, DAY),
            iso_week_period(2026, 3, DAY),
            custom_period(DAY - 3 * ONE, DAY, DAY),
        ):
            with self.subTest(kind=period.kind):
                empty = self.compose(period, [])
                self.assertEqual(
                    empty.range_summary,
                    summarize_range(
                        measure=MEASURE, record_type=RECORD_TYPE, period=period, days=()
                    ),
                )
                self.assertEqual((empty.days, empty.total, empty.complete), ((), None, False))
        # The unit calls summarize_range once, through its module, with its own measure and fresh checked days.
        given = [RangeDay(day.summary, list(day.publication_conditions)) for day in inputs["days"]]
        canned = summarize_range(
            measure=MEASURE,
            record_type=RECORD_TYPE,
            period=inputs["period"],
            days=[RangeDay(day.summary, tuple(day.publication_conditions)) for day in given],
        )
        recorder = Recorder(returned=canned)
        with summarize_replaced(recorder):
            carried = self.compose(inputs["period"], given)
        self.assertEqual(len(recorder.calls), 1)
        args, kwargs = recorder.calls[0]
        self.assertEqual(args, ())
        self.assertEqual(set(kwargs), {"measure", "record_type", "period", "days"})
        self.assertEqual(
            (kwargs["measure"], kwargs["record_type"], kwargs["period"]),
            (MEASURE, RECORD_TYPE, inputs["period"]),
        )
        passed = list(kwargs["days"])
        self.assertEqual(len(passed), len(given))
        for fresh, day in zip(passed, given, strict=False):
            self.assertIs(type(fresh), RangeDay)
            self.assertIsNot(fresh, day)
            self.assertIs(fresh.summary, day.summary)
            self.assertIs(type(fresh.publication_conditions), tuple)
            self.assertEqual(fresh.publication_conditions, tuple(day.publication_conditions))
        self.assertIs(carried.range_summary, canned)
        self.assertEqual(carried, result)

    def test_refused_period_is_input_invalid(self) -> None:
        fixture = built(DAY, [night_on(DAY, 1)])
        days = range_days([fixture])
        for period in (
            custom(DAY, DAY - ONE),
            RangePeriod("last-8-dates", DAY - 7 * ONE, DAY),
            RangePeriod("last-7-dates", DAY - 7 * ONE, DAY),
            RangePeriod("calendar-month", DAY, DAY),
            RangePeriod("iso-week", DAY - ONE, DAY),
            RangePeriod("calendar-year", date(2025, 12, 31), DAY),
            custom(DAY - 366 * ONE, DAY),
            RangePeriod("Custom", DAY, DAY),
            RangePeriod("", DAY, DAY),
        ):
            with self.subTest(kind=period.kind, first=period.first_date):
                self.refused(INVALID, period, days)
                self.refused(INVALID, period, [])
        self.composed(custom(DAY - 365 * ONE, DAY), [fixture])

    def test_invalid_days_are_input_invalid(self) -> None:
        period = custom(DAY - 2 * ONE, DAY + 2 * ONE)
        first = built(DAY - ONE, [night_on(DAY - ONE, 1)])
        second = built(DAY, [night_on(DAY, 2)])
        steps = summary_contract.build_summary(
            measure="daily-steps",
            record_type="steps",
            local_date=DAY + ONE,
            derivation_version="derive-daily-steps@1",
            processor_version="interpret-steps@1",
            source_selection_policy=None,
            evidence=(),
            reported_conditions=(),
            positions=POSITIONS,
            body=None,
        )
        heart = summary_contract.build_summary(
            measure="heart-rate-summary",
            record_type="heart-rate",
            local_date=DAY + ONE,
            derivation_version=DERIVE_V1,
            processor_version="interpret-heart-rate@1",
            source_selection_policy=None,
            evidence=(),
            reported_conditions=(),
            positions=POSITIONS,
            body=None,
        )
        cases = {
            "another measure": [RangeDay(first.summary, []), RangeDay(steps, [])],
            "another record type": [RangeDay(first.summary, []), RangeDay(heart, [])],
            "before the period": [
                RangeDay(built(DAY - 3 * ONE, [night_on(DAY - 3 * ONE, 5)]).summary, [])
            ],
            "after the period": [
                RangeDay(built(DAY + 3 * ONE, [night_on(DAY + 3 * ONE, 5)]).summary, [])
            ],
            "out of order": [RangeDay(second.summary, []), RangeDay(first.summary, [])],
            "repeated date": [
                RangeDay(second.summary, []),
                RangeDay(built(DAY, [night_on(DAY, 3)]).summary, []),
            ],
            "same summary twice": [RangeDay(second.summary, []), RangeDay(second.summary, [])],
            "unknown condition": [RangeDay(first.summary, ["stale"])],
            "evidence condition as publication": [RangeDay(first.summary, ["source-conflict"])],
            "another contract version": [
                RangeDay(forged(first.summary, contract_version="summary-contract@2"), [])
            ],
            "conditions as text": [RangeDay(first.summary, "refresh-failed")],
            "conditions as bytes": [RangeDay(first.summary, cast(Any, b"refresh-failed"))],
            "conditions as None": [RangeDay(first.summary, cast(Any, None))],
            "conditions as a generator": [
                RangeDay(first.summary, (name for name in ["refresh-failed"]))
            ],
            "conditions as a dict": [RangeDay(first.summary, {"refresh-failed": True})],
            "a summary, not a day": [first.summary],
            "a pair, not a day": [(first.summary, [])],
            "None, not a day": [None],
        }
        for label, days in cases.items():
            with self.subTest(label):
                self.refused(INVALID, period, days)
        self.composed(period, [first, (second, ["refresh-failed", "superseded"])])

    def test_range_summary_failures_are_input_invalid(self) -> None:
        inputs = scenario_inputs()
        calls = []

        class Hostile(str):
            def _hook(self, *args):
                calls.append("hook")
                raise ValueError(MARKER_TEXT)

            __eq__ = __hash__ = __str__ = __repr__ = __len__ = __bool__ = _hook

        def refusal(args=None, failure=KEEP):
            """An exact refusal built only through its documented constructor with a documented name; its payload is
            installed through BaseException's own args descriptor. Changing `failure` is optional: the change and
            every read that verifies it run inside one guard. Process control propagates; any other exception from
            either, or a deletion that leaves the attribute in place, returns the reason instead of a refusal."""
            value = RangeSummaryFailure("range-input-invalid")
            if args is not None:
                BASE_ARGS.__set__(value, args)
            if failure is KEEP:
                return value
            try:
                if failure is DELETE:
                    delattr(value, "failure")
                    if hasattr(value, "failure"):
                        return "this RangeSummaryFailure keeps `failure` after deletion"
                else:
                    # Any value, of any type, probes how the dependency stores the attribute.
                    setattr(value, "failure", failure)  # noqa: B010
            except KeyboardInterrupt, SystemExit, GeneratorExit:
                raise
            except BaseException as error:
                return (
                    f"this RangeSummaryFailure refuses changing `failure` ({type(error).__name__})"
                )
            return value

        cases = {
            f"named {name}": refusal((name,))
            for name in (
                "range-period-invalid",
                "range-input-invalid",
                UNSUPPORTED,
                VIOLATED,
                MARKER_TEXT,
            )
        }
        cases.update(
            {
                "hostile text in args": refusal((Hostile(MARKER_TEXT),)),
                "(a) empty args": refusal(()),
                "recording args": refusal((recording_value(calls),)),
                "a name-like str subclass in args": refusal((NamedFailure(VIOLATED),)),
                "(b) failure removed": refusal(failure=DELETE),
                "(b) failure removed, args empty": refusal((), failure=DELETE),
                "hostile failure attribute": refusal(
                    (Hostile(MARKER_TEXT),), failure=Hostile(UNSUPPORTED)
                ),
                "recording failure attribute": refusal(
                    (recording_value(calls),), failure=recording_value(calls)
                ),
            }
        )
        calls.clear()
        for label, exception in cases.items():
            with self.subTest(label):
                if isinstance(exception, str):
                    self.skipTest(exception)
                self.assertIs(type(exception), RangeSummaryFailure)
                recorder = Recorder(raised=exception)
                failure = self.captured(
                    dict(period=inputs["period"], days=list(inputs["days"])), recorder
                )
                self.check_failure(
                    failure, dict(period=inputs["period"], days=inputs["days"]), INVALID
                )
                self.assertEqual(len(recorder.calls), 1)
                self.assertIs(recorder.fired, exception)
        self.assertEqual(calls, [])


# ---- R6 ----


class R6DerivationVersions(Checks):
    def test_unsupported_derivation_version_is_refused(self) -> None:
        period = custom(DAY - 2 * ONE, DAY + 2 * ONE)
        good = [
            built(DAY - 2 * ONE, [night_on(DAY - 2 * ONE, 1)]),
            no_value(DAY - ONE, "missing"),
            derived(DAY, [D.night(3)]),
            no_value(DAY + ONE, "failed"),
            built(DAY + 2 * ONE, [night_on(DAY + 2 * ONE, 5)]),
        ]
        self.composed(period, good)
        for version in (
            DERIVE_V2,
            "derive-sleep-summary@10",
            "derive-daily-steps@1",
            "compose-sleep-range@1",
        ):
            for index, fixture in enumerate(good):
                with self.subTest(
                    version=version, day=index, state=fixture.summary.header.primary_state
                ):
                    days = range_days(good)
                    days[index] = RangeDay(forged(fixture.summary, derivation_version=version), [])
                    self.refused(UNSUPPORTED, period, days)
        # Built directly with the version, as summary-contract@1 accepts it.
        for state in ("measured", "partial", "missing", "unresolved"):
            with self.subTest(built=state):
                if state in VALUED:
                    fixture = built(
                        DAY,
                        [night_on(DAY, 9)],
                        () if state == "measured" else ("quarantined",),
                        derivation=DERIVE_V2,
                    )
                else:
                    fixture = no_value(DAY, state, derivation=DERIVE_V2)
                self.refused(UNSUPPORTED, period, range_days(good[:2] + [fixture] + good[3:]))

    def test_no_body_is_read_before_every_version_is_checked(self) -> None:
        period = custom(DAY - 2 * ONE, DAY + 2 * ONE)
        measured = built(DAY - 2 * ONE, [night_on(DAY - 2 * ONE, 1)])
        malformed = forged(
            measured.summary, known(measured.summary.body_bytes).replace(b",", b", ", 1)
        )
        stray = forged(no_value(DAY - ONE, "missing").summary, measured.summary.body_bytes)
        digest = forged(measured.summary, measured.summary.body_bytes, body_sha256="0" * 64)
        late_missing = forged(
            no_value(DAY + 2 * ONE, "missing").summary, derivation_version=DERIVE_V2
        )
        late_valued = forged(
            built(DAY + 2 * ONE, [night_on(DAY + 2 * ONE, 4)]).summary, derivation_version=DERIVE_V2
        )
        unsupported_malformed = forged(
            forged(measured.summary, derivation_version=DERIVE_V2),
            known(measured.summary.body_bytes) + b" ",
        )
        cases = {
            "malformed body, then an unsupported day": [malformed, late_missing],
            "malformed body, then an unsupported valued day": [malformed, late_valued],
            "stray body, then an unsupported day": [stray, late_missing],
            "wrong digest, then an unsupported day": [digest, late_valued],
            "an unsupported day with a malformed body": [unsupported_malformed],
            "every fault": [malformed, stray, late_missing],
        }
        for label, summaries in cases.items():
            with self.subTest(label):
                self.refused(UNSUPPORTED, period, [RangeDay(summary, []) for summary in summaries])
        for summaries in ([malformed], [stray], [digest]):
            self.refused(INVALID, period, [RangeDay(summary, []) for summary in summaries])

    def test_range_checks_precede_the_version_check(self) -> None:
        period = custom(DAY - 2 * ONE, DAY + 2 * ONE)
        unsupported = forged(built(DAY, [night_on(DAY, 1)]).summary, derivation_version=DERIVE_V2)
        other = built(DAY + ONE, [night_on(DAY + ONE, 2)])
        cases = {
            "out of order": (period, [RangeDay(other.summary, []), RangeDay(unsupported, [])]),
            "unknown publication condition": (period, [RangeDay(unsupported, ["stale"])]),
            "outside the period": (custom(DAY + ONE, DAY + 2 * ONE), [RangeDay(unsupported, [])]),
            "period no builder gives": (
                RangePeriod("last-7-dates", DAY, DAY),
                [RangeDay(unsupported, [])],
            ),
            "repeated date": (period, [RangeDay(unsupported, []), RangeDay(unsupported, [])]),
        }
        for label, (given_period, days) in cases.items():
            with self.subTest(label):
                self.refused(INVALID, given_period, days)
        recorder = Recorder(raised=RangeSummaryFailure("range-input-invalid"))
        with summarize_replaced(recorder):
            self.refused(INVALID, period, [RangeDay(unsupported, [])])
        self.assertEqual(len(recorder.calls), 1)
        self.refused(UNSUPPORTED, period, [RangeDay(unsupported, [])])

    def test_processor_versions_are_not_checked(self) -> None:
        period = custom(DAY - ONE, DAY + 2 * ONE)
        entries = [
            built(DAY - ONE, [night_on(DAY - ONE, 1)], processor="interpret-sleep-session@2"),
            derived(DAY, [D.night(2)]),
            built(
                DAY + ONE,
                [night_on(DAY + ONE, 3)],
                ("quarantined",),
                processor="interpret-sleep-session@99",
            ),
            no_value(DAY + 2 * ONE, "failed", processor="interpret-other-processor@3"),
        ]
        result = self.composed(period, entries)
        self.assertEqual(
            result.range_summary.processor_versions,
            (
                "interpret-other-processor@3",
                "interpret-sleep-session@1",
                "interpret-sleep-session@2",
                "interpret-sleep-session@99",
            ),
        )
        self.assertEqual([day.figures is None for day in result.days], [False, False, False, True])


# ---- R7 ----

T0 = D.at(DAY, -2)  # 2026-01-15T22:00:00Z
# 10 s: 4 s of code 5, 3 s of code 1, 3 s with no stage.
BASE = simple(11, T0, T0 + 10 * NS, (T0, T0 + 4 * NS, 5), (T0 + 4 * NS, T0 + 7 * NS, 1))
# Two sessions of one date that overlap by 5 s, both code 5 throughout.
PAIR = (
    simple(21, T0, T0 + 10 * NS, (T0, T0 + 10 * NS, 5)),
    simple(22, T0 + 5 * NS, T0 + 15 * NS, (T0 + 5 * NS, T0 + 15 * NS, 5)),
)


def base_body() -> dict:
    return body_dict([BASE])


def both(body: dict, **changes) -> dict:
    """Apply the same figure changes to the one session and the totals, keeping the disjoint-sum rule."""
    for key, value in changes.items():
        body["sessions"][0][key] = value
        body["totals"][key] = value
    return body


def text_of_seconds(seconds: int) -> str:
    return str(seconds * NS)


class R7ReadingABody(Checks):
    def test_body_bytes_must_be_strict_canonical_json(self) -> None:
        value = base_body()
        good = encoded(value)
        self.body_read(with_body(DAY, good), "the base body")
        sessions = canonical(value["sessions"]).encode()
        totals = canonical(value["totals"]).encode()
        cases = {
            "empty": b"",
            "not UTF-8": b"\xff" + good,
            "byte order mark": "﻿".encode() + good,
            "trailing space": good + b" ",
            "leading space": b" " + good,
            "newline": good + b"\n",
            "space after a comma": good.replace(b",", b", ", 1),
            "space after a colon": good.replace(b":", b": ", 1),
            "keys out of order": b'{"totals":' + totals + b',"sessions":' + sessions + b"}",
            "duplicate key": b'{"sessions":'
            + sessions
            + b',"sessions":'
            + sessions
            + b',"totals":'
            + totals
            + b"}",
            "escaped digit": good.replace(b'"record_id":"11"', b'"record_id":"\\u0031\\u0031"'),
            "escaped solidus": good.replace(b'"end_time":"2026', b'"end_time":"\\/2026'),
            "fraction": good.replace(b'"session_count":1', b'"session_count":1.0'),
            "half": good.replace(b'"session_count":1', b'"session_count":1.5'),
            "exponent": good.replace(b'"session_count":1', b'"session_count":1e0'),
            "large exponent": good.replace(b'"session_count":1', b'"session_count":1e+21'),
            "upper exponent": good.replace(
                b'"overlapping_session_count":0', b'"overlapping_session_count":0E0'
            ),
            "negative zero": good.replace(
                b'"overlapping_session_count":0', b'"overlapping_session_count":-0'
            ),
            "NaN": good.replace(
                b'"overlapping_session_count":0', b'"overlapping_session_count":NaN'
            ),
            "Infinity": good.replace(
                b'"overlapping_session_count":0', b'"overlapping_session_count":Infinity'
            ),
            "too many digits": good.replace(
                b'"session_count":1', b'"session_count":1' + b"0" * 4999
            ),
            "deep nesting": b'{"sessions":'
            + b"[" * 100_000
            + b"]" * 100_000
            + b',"totals":'
            + totals
            + b"}",
            "lone surrogate": good.replace(b'"record_id":"11"', b'"record_id":"\\ud800"'),
            "invalid UTF-8 in a string": good.replace(
                b'"record_id":"11"', b'"record_id":"\xc3\x28"'
            ),
            "overlong UTF-8": good.replace(b'"record_id":"11"', b'"record_id":"\xc0\xb1\xc0\xb1"'),
            "raw control character": good.replace(b'"record_id":"11"', b'"record_id":"1\n1"'),
            "a list": b"[" + good + b"]",
            "a string": b'"sessions"',
            "null": b"null",
            "two objects": good + good,
        }
        for label, data in cases.items():
            self.assertNotEqual(data, good, label)
            self.body_refused(with_body(DAY, data), label)
        # summary-contract@1 itself accepts the binary64-canonical ones: they are genuine summaries.
        for label in ("half", "large exponent"):
            self.assertEqual(build(DAY, cases[label], [1]).body_bytes, cases[label])

    def test_body_layout_is_exact(self) -> None:
        def changed(edit):
            value = base_body()
            edit(value)
            return value

        def drop(mapping, key):
            del mapping[key]

        cases = {
            "no totals": changed(lambda v: drop(v, "totals")),
            "no sessions": changed(lambda v: drop(v, "sessions")),
            "an extra key": changed(lambda v: v.update(notes="x")),
            "a score": changed(lambda v: v.update(score=1)),
            "no session listed": changed(lambda v: v.update(sessions=[])),
            "sessions as an object": changed(lambda v: v.update(sessions={"0": v["sessions"][0]})),
            "sessions as null": changed(lambda v: v.update(sessions=None)),
            "a session as a list": changed(
                lambda v: v.update(sessions=[list(v["sessions"][0].values())])
            ),
            "a session as text": changed(lambda v: v.update(sessions=["11"])),
            "a session as null": changed(lambda v: v.update(sessions=[None])),
            "a session without stages": changed(lambda v: drop(v["sessions"][0], "stage_ns")),
            "a session without an identity": changed(lambda v: drop(v["sessions"][0], "record_id")),
            "a session with a score": changed(lambda v: v["sessions"][0].update(score="1")),
            "a session key renamed": changed(
                lambda v: v["sessions"][0].update(duration=v["sessions"][0].pop("duration_ns"))
            ),
            "totals as a list": changed(lambda v: v.update(totals=list(v["totals"].values()))),
            "totals as null": changed(lambda v: v.update(totals=None)),
            "totals without overlap": changed(lambda v: drop(v["totals"], "overlap_ns")),
            "totals without a count": changed(lambda v: drop(v["totals"], "session_count")),
            "totals with a mean": changed(lambda v: v["totals"].update(mean_ns="10")),
            "totals with a duration": changed(
                lambda v: v["totals"].update(duration_ns=text_of_seconds(10))
            ),
            "stage_ns as a list": changed(
                lambda v: both(v, stage_ns=[["1", text_of_seconds(3)], ["5", text_of_seconds(4)]])
            ),
            "stage_ns as null": changed(lambda v: both(v, stage_ns=None)),
            "stage_ns as text": changed(lambda v: both(v, stage_ns="1")),
            "stage_ns nested": changed(
                lambda v: both(
                    v, stage_ns={"1": {"ns": text_of_seconds(3)}, "5": text_of_seconds(4)}
                )
            ),
        }
        for label, value in cases.items():
            self.body_refused(with_body(DAY, value), label)

    def test_body_figures_must_agree(self) -> None:
        def changed(edit, sessions=(BASE,), contributors=None):
            value = body_dict(list(sessions))
            edit(value)
            return with_body(DAY, value, contributors or len(sessions))

        def session(value, **changes):
            value["sessions"][0].update(changes)

        refused: dict = {}
        accepted: dict = {}
        # Record identities: positive ASCII decimal text with no leading zero, never repeated in a body.
        for form in (
            "0",
            "011",
            "-11",
            "+11",
            " 11",
            "11 ",
            "11.0",
            "1.1e1",
            "",
            "١١",
            "１１",
            "¹¹",
            11,
            None,
        ):
            refused[f"record_id {form!r}"] = changed(lambda v, f=form: session(v, record_id=f))
        repeated = (simple(11, T0, T0 + 10 * NS), simple(11, T0 + 20 * NS, T0 + 30 * NS))
        refused["a repeated identity"] = changed(lambda v: None, repeated)
        # Instants: projection/v1 UTC text, 0, 3, 6, or 9 fraction digits, a real date in years 0001-9999.
        start = "2026-01-15T22:00:00"
        for form in (
            start + "+00:00",
            start + "z",
            start.replace("T", "t") + "Z",
            start.replace("T", " ") + "Z",
            start + ".0Z",
            start + ".00Z",
            start + ".0000Z",
            start + ".00000Z",
            start + ".0000000Z",
            start + ".00000000Z",
            start + ".0000000000Z",
            start[:-3] + "Z",
            "+" + start + "Z",
            "0" + start + "Z",
            start + ".000+00:00",
            start + "Z ",
            "٢026-01-15T22:00:00Z",
            "2026-01-15T22:00:00.٠٠٠Z",
            1768514400,
            None,
        ):
            refused[f"start_time {form!r}"] = changed(lambda v, f=form: session(v, start_time=f))
        for form in (
            "2026-01-15T22:00:00Z",
            start + ".000Z",
            start + ".000000Z",
            start + ".000000000Z",
        ):
            accepted[f"start_time {form}"] = changed(lambda v, f=form: session(v, start_time=f))
        # Ten seconds apart under naive field arithmetic, so only the calendar or clock fields are wrong.
        for when, end in (
            ("2026-02-30T00:00:00Z", "2026-02-30T00:00:10Z"),
            ("2026-02-29T00:00:00Z", "2026-02-29T00:00:10Z"),
            ("1900-02-29T00:00:00Z", "1900-02-29T00:00:10Z"),
            ("2026-13-01T00:00:00Z", "2026-13-01T00:00:10Z"),
            ("2026-00-10T00:00:00Z", "2026-00-10T00:00:10Z"),
            ("2026-01-00T00:00:00Z", "2026-01-00T00:00:10Z"),
            ("2026-01-32T00:00:00Z", "2026-01-32T00:00:10Z"),
            ("2026-04-31T00:00:00Z", "2026-04-31T00:00:10Z"),
            ("0000-12-31T23:59:59Z", "0001-01-01T00:00:09Z"),
            ("10000-01-01T00:00:00Z", "10000-01-01T00:00:10Z"),
            ("2026-01-15T24:00:00Z", "2026-01-15T24:00:10Z"),
            ("2026-01-15T23:60:00Z", "2026-01-15T23:60:10Z"),
            ("2026-01-15T23:59:60Z", "2026-01-15T23:59:70Z"),
            ("2026-01-15T22:00:00Z", "2026-01-15T21:60:10Z"),
        ):
            refused[f"interval {when}"] = changed(
                lambda v, w=when, e=end: session(v, start_time=w, end_time=e)
            )
        for when, end in (
            ("2000-02-29T00:00:00Z", "2000-02-29T00:00:10Z"),
            ("2024-02-29T23:59:50Z", "2024-03-01T00:00:00Z"),
            ("0001-01-01T00:00:00Z", "0001-01-01T00:00:10Z"),
            ("9999-12-31T23:59:49.999999999Z", "9999-12-31T23:59:59.999999999Z"),
        ):
            accepted[f"interval {when}"] = changed(
                lambda v, w=when, e=end: session(v, start_time=w, end_time=e)
            )
        zero = {name: "0" for name in SESSION_KEYS if name.endswith("_ns")}
        zero_totals = {name: "0" for name in TOTAL_KEYS if name.endswith("_ns")}
        refused["start equals end"] = with_body(
            DAY,
            {
                "sessions": [
                    {
                        **zero,
                        "record_id": "11",
                        "start_time": "2026-01-15T22:00:00Z",
                        "end_time": "2026-01-15T22:00:00Z",
                        "stage_ns": {},
                    }
                ],
                "totals": {
                    **zero_totals,
                    "session_count": 1,
                    "overlapping_session_count": 0,
                    "stage_ns": {},
                },
            },
        )
        refused["start after end"] = changed(
            lambda v: session(
                v, start_time=v["sessions"][0]["end_time"], end_time=v["sessions"][0]["start_time"]
            )
        )
        # Durations: "0" or ASCII digits with no leading zero, as text.
        for form in ("00", "-0", "+0", " 0", "0 ", "0.0", "0e0", "", "٠", "０", 0, None):
            refused[f"mixed_stage_ns {form!r}"] = changed(
                lambda v, f=form: both(v, mixed_stage_ns=f)
            )
            refused[f"session mixed_stage_ns {form!r}"] = changed(
                lambda v, f=form: session(v, mixed_stage_ns=f)
            )
        three = text_of_seconds(3)
        refused["leading zero"] = changed(
            lambda v: both(v, unstaged_ns="0" + three, unclassified_ns="0" + three)
        )
        refused["plus sign"] = changed(
            lambda v: both(v, unstaged_ns="+" + three, unclassified_ns="+" + three)
        )
        refused["totals overlap as a number"] = changed(lambda v: v["totals"].update(overlap_ns=0))
        # Too many digits for int() to convert: a fault to refuse, never an exception to escape.
        huge = "1" + "0" * 4999
        refused["a duration of 5000 digits"] = changed(lambda v: both(v, asleep_ns=huge))
        refused["a stage time of 5000 digits"] = changed(
            lambda v: both(v, stage_ns={"1": three, "5": huge})
        )
        # A record identity has no size limit: summary-contract@1 and derive-sleep-summary@1 write any positive one.
        accepted["an identity of 5000 digits"] = changed(
            lambda v: session(v, record_id=decimal(HUGE_ID))
        )
        small, large = simple(9, T0, T0 + 10 * NS), simple(HUGE_ID, T0, T0 + 10 * NS)
        self.assertEqual(
            [item["record_id"][:2] for item in body_dict([large, small])["sessions"]], ["9", "10"]
        )
        accepted["a short identity before a 5000-digit one"] = changed(
            lambda v: None, (small, large)
        )
        refused["a 5000-digit identity before a short one"] = changed(
            lambda v: v["sessions"].reverse(), (small, large)
        )
        # Two distinct identities that are numerically adjacent, and equal as floats, are told apart exactly.
        near, nearer = simple(HUGE_ID, T0, T0 + 10 * NS), simple(HUGE_ID + 1, T0, T0 + 10 * NS)
        self.assertEqual(body_dict([nearer, near])["sessions"][1]["record_id"][-1], "1")
        accepted["two adjacent 5000-digit identities in order"] = changed(
            lambda v: None, (near, nearer)
        )
        refused["two adjacent 5000-digit identities reversed"] = changed(
            lambda v: v["sessions"].reverse(), (near, nearer)
        )
        refused["a repeated 5000-digit identity"] = changed(
            lambda v: None,
            (simple(HUGE_ID, T0, T0 + 10 * NS), simple(HUGE_ID, T0 + 20 * NS, T0 + 30 * NS)),
        )
        refused["covered as a number"] = changed(lambda v: v["totals"].update(covered_ns=10 * NS))
        # Stage maps: keys are codes 0-7 as decimal text; values are positive.
        four = text_of_seconds(4)
        for key in ("8", "-1", "05", " 5", "٥", "5.0", "five", ""):
            refused[f"stage key {key!r}"] = changed(
                lambda v, k=key: both(v, stage_ns={"1": three, k: four})
            )
        for amount in ("0", "00", "-" + four, "0" + four, int(four), "4e9", None):
            refused[f"stage value {amount!r}"] = changed(
                lambda v, a=amount: both(
                    v,
                    stage_ns={"1": three, "5": four, "3": a}
                    if a in ("0", "00")
                    else {"1": three, "5": a},
                )
            )
        # Session counts: non-negative JSON integers, never booleans or text.
        for form in (True, "1", None, -1, [1]):
            refused[f"session_count {form!r}"] = changed(
                lambda v, f=form: v["totals"].update(session_count=f)
            )
        for form in (False, "0", None, -1):
            refused[f"overlapping_session_count {form!r}"] = changed(
                lambda v, f=form: v["totals"].update(overlapping_session_count=f)
            )
        refused["session_count above the sessions"] = changed(
            lambda v: v["totals"].update(session_count=2), (BASE,), 2
        )
        refused["session_count below the sessions"] = changed(
            lambda v: v["totals"].update(session_count=1), PAIR, 1
        )
        # A session's duration is its end minus its start (overlapping sessions free the totals from its figures).
        refused["duration not end minus start"] = changed(
            lambda v: v["sessions"][0].update(
                duration_ns=text_of_seconds(11),
                stage_ns={"5": text_of_seconds(11)},
                asleep_ns=text_of_seconds(11),
            ),
            PAIR,
        )
        # Order: by start, then end, then identity as a number.
        later = simple(12, T0 + 20 * NS, T0 + 30 * NS)
        refused["sessions out of start order"] = changed(
            lambda v: v["sessions"].reverse(), (BASE, later)
        )
        shorter = simple(13, T0, T0 + 5 * NS)
        refused["sessions out of end order"] = changed(
            lambda v: v["sessions"].reverse(), (BASE, shorter)
        )
        nine, ten_id = simple(9, T0, T0 + 10 * NS), simple(10, T0, T0 + 10 * NS)
        accepted["identities in numeric order"] = changed(lambda v: None, (nine, ten_id))
        self.assertEqual(
            [item["record_id"] for item in body_dict([nine, ten_id])["sessions"]], ["9", "10"]
        )
        refused["identities in text order"] = changed(
            lambda v: v["sessions"].reverse(), (nine, ten_id)
        )
        # Totals: the union, the overlap beyond it, and the sessions that overlap another.
        refused["covered as the sum, not the union"] = changed(
            lambda v: v["totals"].update(
                covered_ns=text_of_seconds(20),
                overlap_ns="0",
                asleep_ns=text_of_seconds(20),
                stage_ns={"5": text_of_seconds(20)},
            ),
            PAIR,
        )
        refused["overlap miscounted"] = changed(
            lambda v: v["totals"].update(overlap_ns=text_of_seconds(4)), PAIR
        )
        refused["overlapping sessions miscounted"] = changed(
            lambda v: v["totals"].update(overlapping_session_count=1), PAIR
        )
        touching = (simple(31, T0, T0 + 10 * NS), simple(32, T0 + 10 * NS, T0 + 20 * NS))
        refused["touching sessions counted as overlapping"] = changed(
            lambda v: v["totals"].update(overlapping_session_count=2), touching
        )
        accepted["touching sessions"] = changed(lambda v: None, touching)
        three_way = PAIR + (simple(23, T0 + 40 * NS, T0 + 50 * NS),)
        accepted["two of three overlapping"] = changed(lambda v: None, three_way)
        self.assertEqual(body_value(three_way)["totals"]["overlapping_session_count"], 2)
        # When no two sessions overlap, every total is the sum of the sessions' figures, each stage code too.
        mixed = (
            simple(41, T0, T0 + 10 * NS, (T0, T0 + 10 * NS, 4), (T0, T0 + 10 * NS, 5)),
            simple(
                42,
                T0 + 20 * NS,
                T0 + 30 * NS,
                (T0 + 20 * NS, T0 + 30 * NS, 4),
                (T0 + 20 * NS, T0 + 30 * NS, 5),
            ),
        )
        refused["class totals not the sum"] = changed(
            lambda v: v["totals"].update(
                asleep_ns=text_of_seconds(12), awake_ns=text_of_seconds(8)
            ),
            mixed,
        )
        codes = (
            simple(43, T0, T0 + 10 * NS, (T0, T0 + 10 * NS, 4)),
            simple(44, T0 + 20 * NS, T0 + 30 * NS, (T0 + 20 * NS, T0 + 30 * NS, 5)),
        )
        refused["stage totals not the sum"] = changed(
            lambda v: v["totals"].update(stage_ns={"4": text_of_seconds(20)}), codes
        )
        bare = (simple(45, T0, T0 + 10 * NS), simple(46, T0 + 20 * NS, T0 + 30 * NS))
        refused["unstaged totals not the sum"] = changed(
            lambda v: v["totals"].update(
                unstaged_ns=text_of_seconds(10), stage_ns={"0": text_of_seconds(10)}
            ),
            bare,
        )
        for label, summary in refused.items():
            self.body_refused(summary, label)
        for label, summary in accepted.items():
            self.body_read(summary, label)

    def test_class_durations_cover_their_stage_codes(self) -> None:
        def single(edit, sessions=(BASE,)):
            value = body_dict(list(sessions))
            edit(value)
            return with_body(DAY, value, len(sessions))

        s = text_of_seconds
        one = simple(51, T0, T0 + NS, (T0, T0 + NS, 5))
        awake_one = simple(52, T0, T0 + NS, (T0, T0 + NS, 1))
        split = simple(53, T0, T0 + 10 * NS, (T0, T0 + 6 * NS, 4), (T0 + 6 * NS, T0 + 10 * NS, 1))
        refused = {
            # (a) alone: the classes do not add up to the session.
            "(a) session": single(lambda v: both(v, asleep_ns=s(5))),
            # (b) alone: the stage partition does not add up.
            "(b) session": single(lambda v: both(v, mixed_stage_ns=s(1))),
            # (c) alone: unclassified time is not the unstaged and unknown-stage time.
            "(c) session": single(lambda v: both(v, awake_ns=s(4), unclassified_ns=s(2))),
            # (d) alone: one second of deep sleep reported as one second awake.
            "(d) deep sleep as awake": single(
                lambda v: both(v, asleep_ns="0", awake_ns=s(1)), (one,)
            ),
            "(d) awake as asleep": single(
                lambda v: both(v, asleep_ns=s(1), awake_ns="0"), (awake_one,)
            ),
            "(d) part of a class": single(
                lambda v: both(v, asleep_ns=s(5), awake_ns=s(5)), (split,)
            ),
            # The same rules on the totals of two overlapping sessions, which are not their sum.
            "(a) totals": single(lambda v: v["totals"].update(asleep_ns=s(16)), PAIR),
            "(b) totals": single(lambda v: v["totals"].update(mixed_stage_ns=s(1)), PAIR),
            "(c) totals": single(
                lambda v: v["totals"].update(stage_ns={"5": s(14)}, unstaged_ns=s(1)), PAIR
            ),
            "(d) totals": single(lambda v: v["totals"].update(asleep_ns="0", awake_ns=s(15)), PAIR),
        }
        for label, summary in refused.items():
            self.body_refused(summary, label)
        # Mixed-stage time may fall in either class: both take part of it, beyond their single-code time.
        both_classes = simple(
            54,
            T0,
            T0 + 10 * NS,
            (T0, T0 + 6 * NS, 4),
            (T0, T0 + 6 * NS, 5),
            (T0 + 6 * NS, T0 + 10 * NS, 1),
            (T0 + 6 * NS, T0 + 10 * NS, 3),
        )
        unknown = simple(55, T0, T0 + 10 * NS, (T0, T0 + 10 * NS, 0), (T0 + 2 * NS, T0 + 4 * NS, 7))
        for label, sessions in (
            ("mixed time in both classes", (both_classes,)),
            ("unknown stage", (unknown,)),
            ("the base session", (BASE,)),
            ("one second of deep sleep", (one,)),
        ):
            totals = sweep(sessions)
            result = self.body_read(with_body(DAY, body_dict(list(sessions)), len(sessions)), label)
            if result is not None:  # a refusal is already recorded by its subtest
                self.assertEqual(result.days[0].figures, figures_model(sessions))
            if label == "mixed time in both classes":
                self.assertEqual(
                    (totals["asleep"], totals["awake"], totals["mixed"]), (6 * NS, 4 * NS, 10 * NS)
                )

    def test_body_must_agree_with_its_header(self) -> None:
        fixture = built(DAY, [BASE])
        summary = fixture.summary
        other = built(DAY, [night_on(DAY, 61)]).summary
        partial = built(DAY, PAIR, ("quarantined",)).summary
        cases = {
            "digest of other bytes": forged(
                summary, body_sha256=sha(known(summary.body_bytes) + b" ")
            ),
            "another day's body": forged(
                summary, other.body_bytes, body_sha256=summary.header.body_sha256
            ),
            "upper-case digest": forged(
                summary, body_sha256=known(summary.header.body_sha256).upper()
            ),
            "no digest": forged(summary, body_sha256=None),
            "no body": dataclasses.replace(summary, body_bytes=None),
            "no body and no digest": forged(summary, None),
            "more contributing than listed": forged(summary, coverage=Coverage(2, 0, 0, 0, 0, 0)),
            "fewer contributing than listed": forged(partial, coverage=Coverage(1, 0, 0, 0, 0, 1)),
            "contributing on the manifest only": build(DAY, summary.body_bytes, [11, 12]),
        }
        for label, value in cases.items():
            self.body_refused(value, label)
        self.body_read(summary, "the built summary")
        self.body_read(partial, "a partial day listing its two contributing sessions")
        self.body_read(other, "another built summary")

    def test_days_without_a_value_carry_no_body_or_digest(self) -> None:
        body = known(built(DAY, [BASE]).summary.body_bytes)
        period = custom(DAY - ONE, DAY + ONE)
        neighbour = built(DAY - ONE, [night_on(DAY - ONE, 1)])
        for state in NO_VALUE_STATES:
            fixture = no_value(DAY, state)
            self.assertIsNone(fixture.summary.body_bytes)
            self.assertIsNone(fixture.summary.header.body_sha256)
            self.composed(period, [neighbour, fixture])
            for label, summary in (
                ("body and digest", forged(fixture.summary, body)),
                ("body only", forged(fixture.summary, body, body_sha256=None)),
                ("digest only", forged(fixture.summary, None, body_sha256=sha(body))),
                ("empty body", forged(fixture.summary, b"")),
                ("empty object", forged(fixture.summary, b"{}")),
            ):
                with self.subTest(state=state, stray=label):
                    self.refused(
                        INVALID, period, [RangeDay(neighbour.summary, []), RangeDay(summary, [])]
                    )
        # Derived no-value days carry neither.
        for nights in (
            [],
            [D.standing(D.night(1), "quarantined")],
            [D.standing(D.night(1), "failed")],
            [D.standing(D.night(1), "policy-pending")],
            [D.standing(D.night(1), "unmodeled")],
        ):
            fixture = derived(DAY, nights)
            self.assertIsNone(fixture.summary.body_bytes)
            self.composed(period, [neighbour, fixture])

    def test_real_derived_bodies_are_read(self) -> None:
        bodies = sessions = mixed = 0
        period = custom(REAL_DATES[0], REAL_DATES[-1])
        for seed in REAL_SEEDS:
            fixtures = real_history(seed)
            for fixture in fixtures:
                if fixture.summary.body_bytes is not None:
                    bodies += 1
                    sessions += len(fixture.sessions)
                    mixed += sweep(fixture.sessions)["mixed"] > 0
            with self.subTest(seed=seed):
                result = self.composed(period, fixtures)
                self.assertTrue(
                    all(
                        day.figures is not None
                        for day in result.days
                        if day.primary_state in VALUED
                    )
                )
        self.assertGreaterEqual(bodies, 150)
        self.assertGreaterEqual(sessions, 300)
        self.assertGreaterEqual(mixed, 30)
        # Instant texts of every fraction width the processor keeps.
        for width in (0, 3, 6, 9):
            night = dataclasses.replace(D.night(70 + width), width=width)
            fixture = derived(DAY, [night])
            self.assertIn(night.start_text.encode(), known(fixture.summary.body_bytes))
            self.composed(custom(DAY, DAY), [fixture])
        # Real derived summaries whose record identities have 5000 digits are read: one identity, collides by it.
        night = dataclasses.replace(
            D.night(1), record_id=HUGE_ID, identity="synthetic-large-identity"
        )
        huge = derived_large(DAY, [night])
        result = self.composed(custom(DAY, DAY), [huge])
        self.assertEqual(result.days[0].figures, figures_model([night]))
        moved = dataclasses.replace(
            night,
            start=night.start + 2 * D.DAY_NS,
            end=night.end + 2 * D.DAY_NS,
            stages=tuple((a + 2 * D.DAY_NS, b + 2 * D.DAY_NS, c) for a, b, c in night.stages),
        )
        result = self.composed(custom(DAY, DAY + 2 * ONE), [huge, built(DAY + 2 * ONE, [moved])])
        self.assertEqual([day.figures for day in result.days], [None, None])
        # Two distinct, numerically adjacent 5000-digit identities with identical endpoints on one measured day.
        twin = dataclasses.replace(
            D.night(1), record_id=HUGE_ID + 1, identity="synthetic-large-identity-b"
        )
        pair = derived_large(DAY, [twin, night])
        self.assertEqual(pair.summary.header.coverage.contributing, 2)
        result = self.composed(custom(DAY, DAY), [pair])
        self.assertEqual(result.days[0].figures, figures_model([night, twin]))
        # The two identities on two dates whose sessions do not overlap: nothing collides or is withheld.
        later = dataclasses.replace(
            D.night(1, DAY + 2 * ONE), record_id=HUGE_ID + 1, identity="synthetic-large-identity-b"
        )
        result = self.composed(
            custom(DAY, DAY + 2 * ONE), [huge, derived_large(DAY + 2 * ONE, [later])]
        )
        self.assertEqual([day.figures is None for day in result.days], [False, False])
        self.assertTrue(result.complete is False and result.range_summary.complete is False)
        result = self.composed(
            custom(DAY, DAY + ONE),
            [
                huge,
                derived_large(
                    DAY + ONE,
                    [
                        dataclasses.replace(
                            later,
                            start=later.start - D.DAY_NS,
                            end=later.end - D.DAY_NS,
                            stages=tuple(
                                (a - D.DAY_NS, b - D.DAY_NS, c) for a, b, c in later.stages
                            ),
                        )
                    ],
                ),
            ],
        )
        self.assertEqual([day.figures is None for day in result.days], [False, False])
        self.assertIs(result.complete, True)
        # The large day: 200 overlapping sessions of 500 stages, where both classes take part of the mixed time.
        large = large_fixture()
        result = self.composed(custom(DAY, DAY), [large])
        figures = known(result.days[0].figures)
        self.assertEqual(figures.session_count, 200)
        self.assertGreater(figures.mixed_stage_ns, 0)
        stage = dict(figures.stage_ns)
        self.assertGreater(figures.asleep_ns, sum(stage[code] for code in ASLEEP))
        self.assertGreater(figures.awake_ns, sum(stage[code] for code in AWAKE))

    def test_body_reader_uses_no_summary_contract_helpers(self) -> None:
        # The checker itself, on synthetic sources with invented private names: each prohibited form is found; each
        # permitted form is not; and each form it cannot be certain of is left to implementation review, recorded
        # as deferred, and never reported.
        prohibited = {
            "import private name": "from .summary_contract import _private_helper",
            "abs import private name": "from activity_tracker_portal.summary_contract import _private_helper as helper",
            "direct call": "from . import summary_contract\nsummary_contract._private_helper(b'')",
            "alias read": "from . import summary_contract as contract\nvalue = contract._private_helper",
            "fully qualified": "import activity_tracker_portal.summary_contract\nactivity_tracker_portal.summary_contract._private_helper",
            "import as": "import activity_tracker_portal.summary_contract as contract\ncontract._private_helper",
            "getattr": "from activity_tracker_portal import summary_contract\ngetattr(summary_contract, '_private_helper')",
            "hasattr": "from . import range_summary_contract\nhasattr(range_summary_contract, '_private_helper')",
            "vars": "from . import summary_contract\nvars(summary_contract)['_private_helper']",
            "__dict__": "from . import derive_sleep_summary\nderive_sleep_summary.__dict__['_private_helper']",
            "from private module": "from ._private_module import public_function",
            "import private module rel": "from . import _private_module",
            "mixed names": "from .summary_contract import _private_helper, PUBLICATION_CONDITIONS",
            "import private module abs": "import activity_tracker_portal._private_module",
            "import_module abs": "import importlib\nimportlib.import_module('activity_tracker_portal._private_module')",
            "import_module rel": "import importlib\nimportlib.import_module('._private_module', 'activity_tracker_portal')",
            "__import__": "__import__('activity_tracker_portal._private_module')",
            "inside function": "def read(data):\n    from . import summary_contract\n    return summary_contract._private_helper(data)",
            "assignment alias module": "from . import summary_contract\nsc = summary_contract\nsc._encode(b'')",
            "assignment alias in function": "from . import summary_contract\n_SC = summary_contract\ndef encode(obj):\n    return _SC._encode(obj)",
            "import_module alias": "from importlib import import_module as _load_module\n_load_module('activity_tracker_portal._private_module')",
            "importlib alias": "import importlib as il\nil.import_module('activity_tracker_portal._private_module')",
            "chained assignment": "from . import summary_contract\na = summary_contract\nb = a\nb._encode(1)",
            "package attr chain": "import activity_tracker_portal as pkg\npkg.summary_contract._encode(1)",
            "package private module attr": "import activity_tracker_portal\nactivity_tracker_portal._private_module",
            "global alias": "_SC = None\ndef setup():\n    global _SC\n    pass\nfrom . import summary_contract as _SC2\n_SC2._x",
            "import_module keyword name": "import importlib\nimportlib.import_module(name='activity_tracker_portal._private_module')",
            "import_module alias keyword": "from importlib import import_module as _load\n_load(name='activity_tracker_portal._private_module')",
            "import_module package keyword": "import importlib\nimportlib.import_module('._private_module', package='activity_tracker_portal')",
            "import_module both keywords": "import importlib\nimportlib.import_module(package='activity_tracker_portal', name='._private_module')",
            "builtin import alias": "from builtins import __import__ as _load\n_load('activity_tracker_portal._private_module')",
            "builtins module import": "import builtins\nbuiltins.__import__('activity_tracker_portal._private_module')",
            "builtins module alias": "import builtins as b\nb.__import__(name='activity_tracker_portal._private_module', fromlist=['x'])",
            "assigned import_module result": "from importlib import import_module\nx = import_module(name='activity_tracker_portal.summary_contract')\nx._private_helper",
            "assigned __import__ with fromlist": "x = __import__('activity_tracker_portal.summary_contract', fromlist=['summary_contract'])\nx._private_helper",
            "assigned __import__ package root": "x = __import__('activity_tracker_portal.summary_contract')\nx.summary_contract._private_helper",
            "class body import then private read": "class K:\n    from . import summary_contract as sc\n    value = sc._private_helper",
            "fromlist private submodule": "__import__('activity_tracker_portal', fromlist=('_private_module',))",
            "fromlist private name of a module": "__import__('activity_tracker_portal.summary_contract', fromlist=['_private_helper'])",
            "relative __import__ with literal package": "__import__('_private_module', {'__package__': 'activity_tracker_portal'}, None, ['x'], 1)",
            "vars get": "from . import summary_contract\nvars(summary_contract).get('_private_helper')",
            "__dict__ get": "from . import summary_contract as sc\nsc.__dict__.get('_private_helper')",
            "fully qualified relative chain": "from . import summary_contract\nimport activity_tracker_portal\nactivity_tracker_portal.summary_contract._private_helper",
        }
        prohibited.update(
            {
                "undeclared module imported": "from . import interpret_sleep_session",
                "undeclared module imported absolutely": "import activity_tracker_portal.operational_store",
                "name from an undeclared module": "from activity_tracker_portal.interpret_steps import PROCESSOR",
                "undeclared module through import_module": "import importlib\nimportlib.import_module('activity_tracker_portal.interpret_steps')",
                "undeclared module in a package fromlist": "__import__('activity_tracker_portal', fromlist=['interpret_steps'])",
                "private module in a set fromlist": "__import__('activity_tracker_portal', fromlist={'_private_module'})",
                "getattr through builtins import": "from builtins import getattr as attribute\nfrom . import summary_contract\nattribute(summary_contract, '_private_helper')",
                "vars through builtins module": "import builtins\nfrom . import summary_contract\nbuiltins.vars(summary_contract)['_private_helper']",
                "vars through assignment": "from . import summary_contract\nnamespace = vars\nnamespace(summary_contract).get('_private_helper')",
                "__import__ through assignment": "load = __import__\nload('activity_tracker_portal._private_module')",
                "subscript target binds nothing": "from . import summary_contract\ntable = {}\ntable[summary_contract.HealthSummary] = 1\nsummary_contract._private_helper",
                "attribute target binds nothing": "from . import summary_contract\nsummary_contract.extra = 1\nsummary_contract._private_helper",
                "deleted subscript binds nothing": "from . import summary_contract\ntable = {}\ndel table[summary_contract]\nsummary_contract._private_helper",
            }
        )
        permitted = {
            "future": "from __future__ import annotations",
            "public": "from . import summary_contract\nsummary_contract.PUBLICATION_CONDITIONS",
            "alias public": "from . import derive_sleep_summary as _derive\n_derive.ASLEEP_CODES",
            "class dunder": "from .range_summary_contract import RangeDay\nRangeDay.__name__",
            "stdlib": "import json\njson.dumps(1)",
            "own private": "class _Refusal(Exception):\n    pass\n_value = _Refusal('x')",
            "hashlib": "import hashlib\nhashlib.sha256(b'')",
            "steps local failure": "def _operation():\n    from . import range_summary_contract as failure\n    return failure.summarize_range\ndef _boundary():\n    try:\n        pass\n    except Exception as failure:\n        failure._note = 1\n        failure.__context__ = None",
            "weight except shadows module alias": "from . import summary_contract as state\nclass _Refusal(Exception):\n    pass\ndef run():\n    try:\n        pass\n    except _Refusal as state:\n        return state._index\ndef other():\n    return state.HealthSummary",
            "hr two readers": "def a():\n    from . import summary_contract as reader\n    return reader.HealthSummary\ndef b():\n    reader = _Reader()\n    return reader._dates()",
            "hr own private import in function": "def calc():\n    from .compose_sleep_range import _read_body\n    from . import compose_sleep_range as me\n    return _read_body, me._read_body",
            "sleep parameter reader": "def _validate(s):\n    from . import summary_contract as reader\n    return reader.HealthSummary\nclass _DecimalReader:\n    def _read(self, text):\n        return text\ndef _apply(reader, text):\n    return reader._read(text)",
            "own absolute": "from activity_tracker_portal.compose_sleep_range import _x\nimport activity_tracker_portal.compose_sleep_range as me\nme._x",
            "lambda param": "from . import summary_contract as sc\nf = lambda sc: sc._x",
            "comprehension var": "from . import summary_contract as sc\n[sc._x for sc in items]",
            "for target": "from . import summary_contract as sc\ndef f(items):\n    for sc in items:\n        sc._x",
            "with target": "from . import summary_contract as sc\ndef f(cm):\n    with cm as sc:\n        sc._x",
            "walrus": "from . import summary_contract as sc\ndef f(v):\n    if (sc := v):\n        sc._x",
            "reassigned local": "from . import summary_contract as sc\ndef f():\n    sc._x\n    sc = object()",
            "importlib non private": "import importlib\nimportlib.import_module('json')",
            "ambiguous deferred": "import random\nfrom . import summary_contract\nif random.random():\n    x = summary_contract\nelse:\n    x = object()\nx._private",
            "match capture": "from . import summary_contract as sc\ndef f(v):\n    match v:\n        case sc:\n            sc._x",
            "stdlib relative import positional": "import importlib\nimportlib.import_module('._parser', 're')",
            "stdlib relative import keyword": "from importlib import import_module\nimport_module('._compiler', package='re')",
            "own module dynamic import": "import importlib\nimportlib.import_module('activity_tracker_portal.compose_sleep_range')",
            "public module dynamic import read": "import importlib\nm = importlib.import_module('activity_tracker_portal.summary_contract')\nm.HealthSummary",
            "class body reads outer helper before alias": "class _Helper:\n    def _digest(self):\n        return 1\nreader = _Helper()\nclass Composer:\n    digest = staticmethod(reader._digest)\n    from . import summary_contract as reader\n    kind = reader.HealthSummary",
            "class body global helper before import": "class _Weights:\n    def _weight(self):\n        return 1\nstate = _Weights()\nclass Reader:\n    unit = state._weight()\n    from . import summary_contract as state",
            "nonlocal rebound to own reader": "from . import summary_contract as _summary\nclass _Decimal:\n    def _read(self, text):\n        return text\ndef value(text):\n    reader = _summary\n    def parse():\n        nonlocal reader\n        reader = _Decimal()\n        return reader._read(text)\n    return parse()",
            "global rebound to own reader": "from . import summary_contract as _summary\nclass _Decimal:\n    def _read(self, text):\n        return text\nreader = _summary\ndef parse(text):\n    global reader\n    reader = _Decimal()\n    return reader._read(text)",
            "relative self through globals": "def read(row):\n    this = __import__('compose_sleep_range', globals(), level=1)\n    return this._vectors(row)",
            "relative self with literal package": "this = __import__('compose_sleep_range', {'__package__': 'activity_tracker_portal'}, None, ['x'], 1)\nthis._vectors",
            "own module import_module relative": "import importlib\nm = importlib.import_module('.compose_sleep_range', 'activity_tracker_portal')\nm._vectors",
            "call-local": "from . import summary_contract as _summary\nclass _LocalConditions:\n    @staticmethod\n    def _condition_names(names, vocab):\n        return names\ndef _publications(names):\n    reader = None\n    def install():\n        nonlocal reader\n        reader = _LocalConditions\n    def select():\n        nonlocal reader\n        reader = _summary\n        install()\n        return reader._condition_names(names, 1)\n    return select()",
            "bare vars of a module": "from . import summary_contract\nnames = list(vars(summary_contract))",
            "public fromlist": "__import__('activity_tracker_portal', fromlist=('summary_contract',))",
            "class attr not visible in method": "from . import summary_contract as sc\nclass K:\n    sc = None\n    def m(self, sc):\n        return sc._x",
        }
        deferred = {
            "relative __import__": "__import__('_private_module', globals(), None, ['x'], 1)",
            "nonlocal import then private call": "def _publication(given):\n    reader = None\n    def ordered():\n        nonlocal reader\n        from . import summary_contract as reader\n        return reader._private_helper(given)\n    return ordered()",
            "global import then private call": "reader = None\ndef ordered(given):\n    global reader\n    from . import summary_contract as reader\n    return reader._private_helper(given)",
            "call-private": "from . import summary_contract as _summary\nclass _LocalConditions:\n    pass\ndef _publications(names):\n    reader = None\n    def install():\n        nonlocal reader\n        reader = _summary\n    def select():\n        nonlocal reader\n        reader = _LocalConditions\n        install()\n        return reader._condition_names(names, 1)\n    return select()",
            "non-literal package": "import importlib\nimportlib.import_module('._private_module', package=pkg)",
            "globals anchor": "__import__('_private_module', namespace, None, ['x'], 1)",
            "star import": "from activity_tracker_portal.summary_contract import *",
            "exec": "exec('from . import summary_contract')",
            "globals unpacked over a literal anchor": "__import__('_parseaddr', {'__package__': 'activity_tracker_portal', **other}, level=1)",
            "globals unpacked to the unit itself": "reader = __import__('', {'__package__': 'activity_tracker_portal.summary_contract', **{'__package__': __name__}}, fromlist=('_vector',), level=1)\nreader._vector",
            "scalar fromlist": "__import__('activity_tracker_portal', fromlist=False)",
            "unpacked keyword arguments": "__import__('activity_tracker_portal._private_module', **options)",
            "computed globals value": "__import__('_private_module', {'__package__': package}, None, ['x'], 1)",
            "rebound builtin": "from . import summary_contract\ngetattr = object\ngetattr(summary_contract, '_private_helper')",
        }
        # One source per binding form: each makes `sc` uncertain, so its private access is deferred, not reported.
        binding_forms = {
            "other assignment": "sc = object()",
            "augmented assignment": "sc += 1",
            "tuple target": "sc, other = 1, 2",
            "list target": "[sc] = [1]",
            "starred target": "*sc, = [1]",
            "del": "del sc",
            "for target": "for sc in []:\n    pass",
            "async for target": "async def run(items):\n    async for sc in items:\n        pass",
            "with target": "with manager as sc:\n    pass",
            "async with target": "async def run(manager):\n    async with manager as sc:\n        pass",
            "except target": "try:\n    pass\nexcept Exception as sc:\n    pass",
            "walrus target": "(sc := 1)",
            "comprehension variable": "[sc for sc in []]",
            "def": "def sc():\n    pass",
            "async def": "async def sc():\n    pass",
            "class": "class sc:\n    pass",
            "lambda parameter": "run = lambda sc: sc",
            "positional-only parameter": "def run(sc, /):\n    pass",
            "*args": "def run(*sc):\n    pass",
            "keyword-only parameter": "def run(*, sc):\n    pass",
            "**kwargs": "def run(**sc):\n    pass",
            "import of something else": "import json as sc",
            "global declaration": "def run():\n    global sc",
            "nonlocal declaration": "def outer():\n    sc = 1\n    def inner():\n        nonlocal sc",
            "match capture": "match value:\n    case sc:\n        pass",
            "match star": "match value:\n    case [*sc]:\n        pass",
            "match mapping rest": "match value:\n    case {**sc}:\n        pass",
            "match as": "match value:\n    case [1] as sc:\n        pass",
            "type alias": "type sc = int",
            "type parameter": "def run[sc]():\n    pass",
            "parameter specification": "def run[**sc]():\n    pass",
            "variadic type parameter": "class Holder[*sc]:\n    pass",
            "type alias parameter": "type Alias[sc] = list[sc]",
        }
        base = "from . import summary_contract as sc\nsc._private_helper\n"
        self.assertTrue(private_access(base))
        for label, form in binding_forms.items():
            deferred[f"binding form: {label}"] = base + form
        for label, source in prohibited.items():
            with self.subTest(prohibited=label):
                self.assertTrue(private_access(source))
        for label, source in permitted.items():
            with self.subTest(permitted=label):
                self.assertEqual(private_access(source), [])
        for label, source in deferred.items():
            with self.subTest(deferred=label):
                self.assertEqual(private_access(source), [])
                self.assertTrue(deferred_access(source))
        # This unit's own source certainly reaches no private name of another published module.
        path = Path(unit.__file__)
        self.assertEqual(private_access(path.read_text(encoding="utf-8")), [])


# ---- R8 ----


class R8WhichDaysContribute(Checks):
    def test_measured_and_partial_days_contribute_whole_bodies(self) -> None:
        # The spec's worked example: a last-7-dates period ending 2026-11-28 with three days given.
        day1, day2, day3 = date(2026, 11, 24), date(2026, 11, 25), date(2026, 11, 26)
        start = D.at(day1, -2)
        first = simple(
            101,
            start,
            start + 8 * HOUR,
            (start, start + 7 * HOUR, 4),
            (start + 7 * HOUR, start + 7 * HOUR + 30 * MIN, 1),
        )
        second_start = D.at(day2, -1)
        second = simple(
            102, second_start, second_start + 6 * HOUR, (second_start, second_start + 6 * HOUR, 5)
        )
        quarantined = D.standing(simple(103, D.at(day2, 1), D.at(day2, 3)), "quarantined")
        entries = [derived(day1, [first]), derived(day2, [second, quarantined]), derived(day3, [])]
        self.assertEqual(
            [fixture.summary.header.primary_state for fixture in entries],
            ["measured", "partial", "missing"],
        )
        period = preset_period(7, date(2026, 11, 28))
        result = self.composed(period, entries)
        summary = result.range_summary
        self.assertEqual(
            (
                len(summary.valued_dates),
                len(summary.absent_dates),
                dict(summary.primary_state_counts)["missing"],
                summary.complete,
            ),
            (2, 4, 1, False),
        )
        self.assertEqual(len(result.days), 3)
        self.assertEqual([day.figures is None for day in result.days], [False, False, True])
        self.assertEqual(result.days[2].primary_state, "missing")
        total = known(result.total)
        self.assertEqual(
            (
                total.session_count,
                total.asleep_ns,
                total.awake_ns,
                total.unclassified_ns,
                total.covered_ns,
            ),
            (2, 13 * HOUR, 30 * MIN, 30 * MIN, 14 * HOUR),
        )
        self.assertFalse(result.complete)
        self.assertEqual(summary.coverage.quarantined, 1)
        # A partial day contributes its whole body: every contributing session, never its other records.
        nights = [
            D.night(1),
            D.night(2, shift=45 * MIN),
            D.standing(D.night(3), "quarantined"),
            D.standing(D.night(4), "in-conflict"),
            D.standing(D.night(5), "unmodeled"),
            D.standing(D.night(6), "failed-after-revision"),
        ]
        partial = derived(DAY, nights)
        self.assertEqual(partial.summary.header.primary_state, "partial")
        self.assertEqual({item.record_id for item in partial.sessions}, {1, 2})
        result = self.composed(custom(DAY, DAY), [partial])
        self.assertEqual(result.days[0].figures, figures_model(partial.sessions))
        self.assertEqual(result.total, result.days[0].figures)

    def test_days_with_publication_conditions_contribute(self) -> None:
        period = custom(DAY - ONE, DAY + ONE)
        neighbour = derived(DAY - ONE, [D.night(1, DAY - ONE)])
        later = derived(DAY + ONE, [D.night(3, DAY + ONE)])
        clean = self.composed(period, [neighbour, derived(DAY, [D.night(2)]), later])
        self.assertTrue(clean.complete)
        self.assertTrue(clean.range_summary.complete)
        for fixture in (
            derived(DAY, [D.night(2)]),
            built(DAY, [night_on(DAY, 2)], ("unresolved",)),
        ):
            for name in PUBLICATION_NAMES:
                with self.subTest(state=fixture.summary.header.primary_state, condition=name):
                    result = self.composed(period, [neighbour, (fixture, [name]), later])
                    self.assertEqual(result.days[1].publication_conditions, (name,))
                    self.assertEqual(result.days[1].figures, figures_model(fixture.sessions))
                    self.assertEqual(
                        dict(result.range_summary.publication_condition_counts)[name], 1
                    )
                    self.assertFalse(result.complete)
        everything = self.composed(
            period,
            [neighbour, (derived(DAY, [D.night(2)]), list(reversed(PUBLICATION_NAMES))), later],
        )
        self.assertEqual(everything.days[1].publication_conditions, PUBLICATION_NAMES)

    def test_days_without_a_value_add_nothing(self) -> None:
        period = custom(DAY - 3 * ONE, DAY + 3 * ONE)
        valued = derived(DAY, [D.night(1)])
        derived_days = {
            "missing": derived(DAY - 3 * ONE, []),
            "failed": derived(DAY - 2 * ONE, [D.standing(D.night(2, DAY - 2 * ONE), "failed")]),
            "quarantined": derived(DAY - ONE, [D.standing(D.night(3, DAY - ONE), "quarantined")]),
            "policy-pending": derived(
                DAY + ONE, [D.standing(D.night(4, DAY + ONE), "policy-pending")]
            ),
            "unresolved": derived(
                DAY + 2 * ONE, [D.standing(D.night(5, DAY + 2 * ONE), "unmodeled")]
            ),
        }
        for state, fixture in derived_days.items():
            self.assertEqual(fixture.summary.header.primary_state, state)
        entries = sorted(
            list(derived_days.values()) + [valued], key=lambda fixture: fixture.local_date
        )
        result = self.composed(period, entries)
        self.assertEqual(result.total, figures_model(valued.sessions))
        self.assertEqual(
            [day.primary_state for day in result.days if day.figures is None],
            list(
                state
                for state in ("missing", "failed", "quarantined", "policy-pending", "unresolved")
            ),
        )
        only = self.composed(period, [fixture for fixture in entries if fixture is not valued])
        self.assertIsNone(only.total)
        self.assertTrue(all(day.figures is None for day in only.days))
        self.assertEqual(len(only.days), 5)
        for state in NO_VALUE_STATES:
            with self.subTest(built=state):
                self.composed(custom(DAY, DAY + ONE), [valued, no_value(DAY + ONE, state)])

    def test_absent_dates_add_nothing(self) -> None:
        period = preset_period(30, DAY + 10 * ONE)
        entries = [derived(DAY, [D.night(1)]), built(DAY + 5 * ONE, [night_on(DAY + 5 * ONE, 2)])]
        result = self.composed(period, entries)
        self.assertEqual(len(result.days), 2)
        self.assertEqual(len(result.range_summary.absent_dates), 28)
        self.assertEqual(
            result.total,
            summed([figures_model(entries[0].sessions), figures_model(entries[1].sessions)]),
        )
        nothing = self.composed(period, [])
        self.assertEqual((nothing.days, nothing.total, nothing.complete), ((), None, False))
        self.assertEqual(len(nothing.range_summary.absent_dates), 30)


# ---- R9 ----


def stale_pair(overlap_ns: int, *, gap_ns: int = 0):
    """A night ending on DAY and a night ending on DAY + 1 that starts `overlap_ns` before the first ends,
    each derived without the other, as a kept prior result could be."""
    first = D.night(1)
    start = first.end - overlap_ns + gap_ns
    second = simple(2, start, D.at(DAY + ONE, 1), (start, D.at(DAY + ONE, 1), 5))
    return derived(DAY, [first]), derived(DAY + ONE, [second])


class R9NoTimeCountedTwice(Checks):
    def test_cross_date_overlap_withholds_both_dates(self) -> None:
        period = custom(DAY - ONE, DAY + 3 * ONE)
        before = derived(DAY - ONE, [D.night(5, DAY - ONE)])
        far = derived(DAY + 3 * ONE, [D.night(6, DAY + 3 * ONE)])
        for overlap_ns in (1, 30 * MIN, 8 * HOUR):
            with self.subTest(overlap_ns=overlap_ns):
                first, second = stale_pair(overlap_ns)
                self.assertEqual(
                    (first.summary.header.primary_state, second.summary.header.primary_state),
                    ("measured", "measured"),
                )
                result = self.composed(period, [before, first, second, far])
                self.assertEqual(
                    [day.figures is None for day in result.days], [False, True, True, False]
                )
                self.assertEqual(
                    result.total,
                    summed([figures_model(before.sessions), figures_model(far.sessions)]),
                )
                self.assertFalse(result.complete)
        # A chain: DAY collides with DAY + 1, and DAY + 1 with DAY + 2. Withholding one releases none.
        first, second = stale_pair(HOUR)
        third_start = D.at(DAY + ONE, 0)
        third = derived(
            DAY + 2 * ONE,
            [simple(3, third_start, D.at(DAY + 2 * ONE, 1), (third_start, third_start + HOUR, 1))],
        )
        result = self.composed(period, [before, first, second, third, far])
        self.assertEqual(
            [day.figures is None for day in result.days], [False, True, True, True, False]
        )
        # A night of three sessions where only one collides is withheld whole.
        many = derived(
            DAY + 2 * ONE,
            [
                D.night(7, DAY + 2 * ONE),
                simple(8, D.at(DAY + 2 * ONE, 8), D.at(DAY + 2 * ONE, 9)),
                simple(9, D.at(DAY + ONE, 0, 30), D.at(DAY + 2 * ONE, 0, 15)),
            ],
        )
        self.assertEqual(many.summary.header.primary_state, "measured")
        result = self.composed(period, [before, second, many])
        self.assertEqual([day.figures is None for day in result.days], [False, True, True])
        self.assertIsNotNone(result.total)
        # Neither date is preferred: a partial day, a day with refresh-failed, and a measured day are all withheld.
        partial = derived(DAY, [D.night(1), D.standing(D.night(4), "quarantined")])
        for entries in (
            [before, (partial, ["refresh-failed"]), second],
            [before, partial, (second, ["conflicted"])],
        ):
            result = self.composed(period, entries)
            self.assertEqual([day.figures is None for day in result.days], [False, True, True])
            self.assertEqual(
                [day.publication_conditions for day in result.days],
                [
                    (),
                    *[tuple(entry[1]) if isinstance(entry, tuple) else () for entry in entries[1:]],
                ],
            )

    def test_repeated_session_withholds_both_dates(self) -> None:
        period = custom(DAY - 2 * ONE, DAY + 2 * ONE)
        # The same record placed two days apart, as after a correction moved it: no overlap, the same identity.
        moved = derived(DAY + 2 * ONE, [D.night(7, DAY + 2 * ONE)])
        here = derived(DAY, [D.night(7)])
        kept = derived(DAY - ONE, [D.night(8, DAY - ONE)])
        result = self.composed(period, [kept, here, moved])
        self.assertEqual([day.figures is None for day in result.days], [False, True, True])
        # The same record and the same instants on two dates, under different end offsets.
        night = simple(9, D.at(DAY, -3), D.at(DAY, 1), (D.at(DAY, -3), D.at(DAY, 1), 6))
        shifted = dataclasses.replace(night, start_offset=-120, end_offset=-120)
        self.assertEqual((night.wake, shifted.wake), (DAY, DAY - ONE))
        result = self.composed(
            period, [derived(DAY - ONE, [shifted]), derived(DAY, [night]), moved]
        )
        self.assertEqual([day.figures is None for day in result.days], [True, True, False])
        self.assertEqual(result.total, figures_model(moved.sessions))
        # Built bodies: the identity alone decides, whatever the instants.
        first = built(DAY - 2 * ONE, [night_on(DAY - 2 * ONE, 500)])
        second = built(DAY + 2 * ONE, [night_on(DAY + 2 * ONE, 500, codes=(1,))])
        result = self.composed(period, [first, kept, second])
        self.assertEqual([day.figures is None for day in result.days], [True, False, True])

    def test_touching_sessions_do_not_collide(self) -> None:
        period = custom(DAY, DAY + ONE)
        first, second = stale_pair(0)
        result = self.composed(period, [first, second])
        self.assertEqual([day.figures is None for day in result.days], [False, False])
        self.assertEqual(
            known(result.total).covered_ns,
            sum(item.end - item.start for item in first.sessions + second.sessions),
        )
        self.assertTrue(result.complete)
        first, second = stale_pair(0, gap_ns=1)
        self.assertTrue(self.composed(period, [first, second]).complete)
        first, second = stale_pair(1)
        self.assertFalse(self.composed(period, [first, second]).complete)
        # Derived from one history that holds both, the touching nights are both measured too.
        history = [
            D.night(1),
            simple(2, D.night(1).end, D.at(DAY + ONE, 1), (D.night(1).end, D.at(DAY + ONE, 1), 5)),
        ]
        both_days = [derived(DAY, history), derived(DAY + ONE, history)]
        self.assertEqual(
            [fixture.summary.header.primary_state for fixture in both_days],
            ["measured", "measured"],
        )
        self.assertTrue(self.composed(period, both_days).complete)

    def test_current_derivations_never_collide(self) -> None:
        # One history holding a cross-date overlap: derive-sleep-summary@1 makes it unresolved on both dates.
        first = D.night(1)
        second = simple(
            2, first.end - HOUR, D.at(DAY + ONE, 1), (first.end - HOUR, D.at(DAY + ONE, 1), 5)
        )
        third = D.night(3, DAY + ONE, shift=-30 * MIN)
        history = [first, second, third, D.night(4, DAY - ONE)]
        fixtures = [derived(day, history) for day in (DAY - ONE, DAY, DAY + ONE)]
        self.assertEqual(
            [fixture.summary.header.primary_state for fixture in fixtures],
            ["measured", "unresolved", "partial"],
        )
        result = self.composed(custom(DAY - ONE, DAY + ONE), fixtures)
        self.assertEqual([day.figures is None for day in result.days], [False, True, False])
        # Every generated history, derived on all its dates, composes with nothing withheld.
        for seed in list(REAL_SEEDS)[:60]:
            with self.subTest(seed=seed):
                result = self.compose(
                    custom(REAL_DATES[0], REAL_DATES[-1]), range_days(real_history(seed))
                )
                for day in result.days:
                    self.assertEqual(day.figures is None, day.primary_state not in VALUED)

    def test_withheld_days_are_valued_days_without_figures(self) -> None:
        period = custom(DAY - 2 * ONE, DAY + 3 * ONE)
        first, second = stale_pair(2 * HOUR)
        entries = [
            no_value(DAY - 2 * ONE, "failed"),
            derived(DAY - ONE, [D.night(5, DAY - ONE)]),
            first,
            second,
            no_value(DAY + 2 * ONE, "missing"),
            built(DAY + 3 * ONE, [night_on(DAY + 3 * ONE, 9)]),
        ]
        result = self.composed(period, entries)
        withheld = [
            day.local_date
            for day in result.days
            if day.primary_state in VALUED and day.figures is None
        ]
        self.assertEqual(withheld, [DAY, DAY + ONE])
        self.assertEqual(
            result.range_summary,
            summarize_range(
                measure=MEASURE, record_type=RECORD_TYPE, period=period, days=range_days(entries)
            ),
        )
        self.assertEqual(
            result.range_summary.valued_dates, (DAY - ONE, DAY, DAY + ONE, DAY + 3 * ONE)
        )
        self.assertRegex(repr(result), r"(?<![0-9])2(?![0-9])")
        self.assertRegex(repr(result), r"(?<![0-9])6(?![0-9])")
        for seed in range(40):
            generated_period, generated = generated_range(seed)
            with self.subTest(seed=seed):
                result = self.composed(generated_period, generated)
                valued = [
                    (f.local_date, f.sessions)
                    for f, _ in generated
                    if f.summary.header.primary_state in VALUED
                ]
                self.assertEqual(
                    {
                        day.local_date
                        for day in result.days
                        if day.primary_state in VALUED and day.figures is None
                    },
                    withheld_model(valued),
                )


# ---- R10 ----


class R10EntriesAndTotal(Checks):
    def test_day_entries_follow_the_given_days(self) -> None:
        period = custom(DAY - 3 * ONE, DAY + 3 * ONE)
        entries = [
            (
                derived(
                    DAY - 3 * ONE,
                    [D.night(1, DAY - 3 * ONE), D.night(2, DAY - 3 * ONE, origin=D.ORIGIN_B)],
                ),
                ["superseded", "conflicted", "superseded"],
            ),
            (
                built(DAY - ONE, [night_on(DAY - ONE, 3)], ("in-conflict",), policy=MARKER_POLICY),
                (),
            ),
            (no_value(DAY, "quarantined"), ["refresh-failed"]),
            (
                derived(DAY + 3 * ONE, [D.night(4, DAY + 3 * ONE)]),
                ["reconciliation-pending", "newer-evidence-pending"],
            ),
        ]
        result = self.composed(period, entries)
        self.assertEqual(
            [day.local_date for day in result.days], [DAY - 3 * ONE, DAY - ONE, DAY, DAY + 3 * ONE]
        )
        self.assertEqual(
            [day.primary_state for day in result.days],
            ["unresolved", "partial", "quarantined", "measured"],
        )
        self.assertEqual(result.days[0].evidence_conditions, ("selection-unresolved",))
        self.assertEqual(
            result.days[1].evidence_conditions, ("inferred-attribution", "source-conflict")
        )
        self.assertEqual(
            [day.publication_conditions for day in result.days],
            [
                ("conflicted", "superseded"),
                (),
                ("refresh-failed",),
                ("newer-evidence-pending", "reconciliation-pending"),
            ],
        )
        for day, (fixture, _) in zip(result.days, entries, strict=False):
            self.assertEqual(day.evidence_conditions, fixture.summary.header.evidence_conditions)
        # Every collection kind gives vocabulary order, each name once.
        names = ["superseded", "refresh-failed", "conflicted", "refresh-failed"]
        for given in (names, tuple(names), set(names), frozenset(names)):
            with self.subTest(type(given).__name__):
                result = self.compose(period, [RangeDay(entries[2][0].summary, given)])
                self.assertEqual(
                    result.days[0].publication_conditions,
                    ("conflicted", "refresh-failed", "superseded"),
                )

    def test_figures_are_exact_sums(self) -> None:
        period = custom(DAY - ONE, DAY + ONE)
        odd = simple(
            11,
            D.at(DAY, -1, 0, 0, 1),
            D.at(DAY, 5, 0, 0, 999_999_999),
            (D.at(DAY, -1, 0, 0, 1), D.at(DAY, 2, 0, 0, 123_456_789), 6),
            (D.at(DAY, 1), D.at(DAY, 3, 0, 0, 7), 2),
            (D.at(DAY, 4), D.at(DAY, 4, 0, 0, 1), 3),
        )
        entries = [
            derived(DAY - ONE, [D.night(1, DAY - ONE), D.night(2, DAY - ONE, shift=17 * MIN + 3)]),
            built(DAY, [odd, simple(12, D.at(DAY, 4, 30), D.at(DAY, 5, 30, 0, 5))]),
            derived(DAY + ONE, [D.night(3, DAY + ONE, shift=-250_000_001)]),
        ]
        result = self.composed(period, entries)
        total = known(result.total)
        for name in FIGURE_FIELDS[:-1]:
            self.assertEqual(
                getattr(total, name), sum(getattr(day.figures, name) for day in result.days), name
            )
        for code in STAGE_CODES:
            self.assertEqual(
                total.stage_ns[code][1],
                sum(known(day.figures).stage_ns[code][1] for day in result.days),
            )
        self.assertEqual(
            known(result.days[1].figures).covered_ns,
            D.at(DAY, 5, 30, 0, 5) - D.at(DAY, -1, 0, 0, 1),
        )
        for seed in range(12):
            generated_period, generated = generated_range(100 + seed)
            with self.subTest(seed=seed):
                self.composed(generated_period, generated)

    def test_stage_breakdown_lists_every_code(self) -> None:
        cases = {
            "one code": [simple(1, T0, T0 + HOUR, (T0, T0 + HOUR, 5))],
            "no stages": [simple(2, T0, T0 + HOUR)],
            "every code": [
                simple(
                    3, T0, T0 + 8 * MIN, *((T0 + k * MIN, T0 + (k + 1) * MIN, k) for k in range(8))
                )
            ],
            "mixed only": [simple(4, T0, T0 + MIN, (T0, T0 + MIN, 3), (T0, T0 + MIN, 7))],
        }
        for label, sessions in cases.items():
            with self.subTest(label):
                result = self.composed(custom(DAY, DAY), [built(DAY, sessions)])
                stage = known(result.days[0].figures).stage_ns
                self.assertEqual([pair[0] for pair in stage], list(STAGE_CODES))
                self.assertEqual(stage, figures_model(sessions).stage_ns)
                self.assertEqual(known(result.total).stage_ns, stage)
        self.assertEqual(
            self.compose(
                custom(DAY, DAY), range_days([built(DAY, cases["no stages"])])
            ).total.stage_ns,
            tuple((code, 0) for code in STAGE_CODES),
        )
        self.assertEqual(
            dict(
                self.compose(
                    custom(DAY, DAY), range_days([built(DAY, cases["one code"])])
                ).total.stage_ns
            ),
            {**dict.fromkeys(STAGE_CODES, 0), 5: HOUR},
        )

    def test_figures_partition_covered_time(self) -> None:
        checked = 0
        for seed in range(30):
            period, entries = generated_range(200 + seed)
            result = self.composed(period, entries)
            summed_sessions = [
                item
                for fixture, _ in entries
                for item in fixture.sessions
                if fixture.local_date in {day.local_date for day in result.days if day.figures}
            ]
            for figures in [day.figures for day in result.days if day.figures] + (
                [result.total] if result.total else []
            ):
                checked += 1
                self.assertEqual(
                    figures.asleep_ns + figures.awake_ns + figures.unclassified_ns,
                    figures.covered_ns,
                )
                self.assertEqual(
                    figures.unstaged_ns
                    + figures.mixed_stage_ns
                    + sum(ns for _, ns in figures.stage_ns),
                    figures.covered_ns,
                )
            if result.total is not None:
                # Summed sessions of different dates never overlap, so the total covers their union.
                self.assertEqual(known(result.total).covered_ns, sweep(summed_sessions)["covered"])
                same_date_overlap = sum(
                    known(day.figures).overlap_ns for day in result.days if day.figures
                )
                self.assertEqual(known(result.total).overlap_ns, same_date_overlap)
                self.assertEqual(
                    known(result.total).overlap_ns,
                    sum(item.end - item.start for item in summed_sessions)
                    - known(result.total).covered_ns,
                )
        self.assertGreater(checked, 60)

    def test_long_ranges_stay_exact(self) -> None:
        # 366 dates, each with one session of 27 years, end to end: the total passes 2**64 nanoseconds.
        period = calendar_year_period(2028, date(2029, 1, 1))
        entries = []
        for index, day in enumerate(dates_of(period)):
            start = D.at(date(1 + 27 * index, 1, 1)) + 1
            end = D.at(date(28 + 27 * index, 1, 1)) + 1
            middle = start + (end - start) // 3
            entries.append(
                built(
                    day, [simple(index + 1, start, end, (start, middle, 4), (middle, end - 7, 3))]
                )
            )
        result = self.composed(period, entries)
        total = known(result.total)
        self.assertEqual(len(result.days), 366)
        self.assertGreater(total.covered_ns, 2**64)
        self.assertEqual(total.covered_ns, D.at(date(28 + 27 * 365, 1, 1)) - D.at(date(1, 1, 1)))
        self.assertEqual(total.unstaged_ns, 7 * 366)
        self.assertEqual(total.asleep_ns + total.awake_ns + total.unclassified_ns, total.covered_ns)
        self.assertEqual(total.asleep_ns, sum(known(day.figures).asleep_ns for day in result.days))
        self.assertEqual(
            total.asleep_ns,
            sum(
                (D.at(date(28 + 27 * k, 1, 1)) - D.at(date(1 + 27 * k, 1, 1))) // 3
                for k in range(366)
            ),
        )
        self.assertTrue(result.complete)

    def test_range_without_summed_days_has_no_total(self) -> None:
        period = custom(DAY - ONE, DAY + ONE)
        self.assertIsNone(self.composed(period, []).total)
        self.assertIsNone(
            self.composed(period, [no_value(DAY, state) for state in ("failed",)]).total
        )
        first, second = stale_pair(HOUR)
        result = self.composed(period, [no_value(DAY - ONE, "missing"), first, second])
        self.assertIsNone(result.total)
        self.assertEqual([day.figures for day in result.days], [None, None, None])
        self.assertFalse(result.complete)

    def test_generated_ranges_match_the_model(self) -> None:
        withheld = collisions = 0
        for seed in range(80):
            period, entries = generated_range(seed)
            valued = [
                (f.local_date, f.sessions)
                for f, _ in entries
                if f.summary.header.primary_state in VALUED
            ]
            count = len(withheld_model(valued))
            withheld += count
            collisions += count > 0
            with self.subTest(seed=seed):
                self.composed(period, entries)
        self.assertGreater((withheld, collisions), (20, 10))


# ---- R11 ----


class R11Completeness(Checks):
    def test_complete_requires_a_complete_range_and_nothing_withheld(self) -> None:
        period = custom(DAY - ONE, DAY + ONE)
        first, second = stale_pair(HOUR)
        clean = [
            derived(DAY - ONE, [D.night(5, DAY - ONE)]),
            derived(DAY, [D.night(1)]),
            derived(DAY + ONE, [D.night(6, DAY + ONE)]),
        ]
        complete = self.composed(period, clean)
        self.assertTrue(complete.complete)
        self.assertIs(complete.complete, True)
        # Two measured, unqualified dates that collide: the shared range is complete, the Sleep range is not.
        colliding = self.composed(period, [clean[0], first, second])
        self.assertTrue(colliding.range_summary.complete)
        self.assertIs(colliding.complete, False)
        for label, entries in (
            (
                "partial",
                [
                    clean[0],
                    derived(DAY, [D.night(1), D.standing(D.night(4), "quarantined")]),
                    clean[2],
                ],
            ),
            ("absent", clean[:2]),
            ("missing", [clean[0], no_value(DAY, "missing"), clean[2]]),
            ("condition", [clean[0], (clean[1], ["newer-evidence-pending"]), clean[2]]),
        ):
            with self.subTest(label):
                result = self.composed(period, entries)
                self.assertFalse(result.range_summary.complete)
                self.assertIs(result.complete, False)
        # It never claims more than the carried RangeSummary.
        canned = dataclasses.replace(
            summarize_range(
                measure=MEASURE, record_type=RECORD_TYPE, period=period, days=range_days(clean)
            ),
            complete=False,
        )
        with summarize_replaced(Recorder(returned=canned)):
            result = self.compose(period, range_days(clean))
        self.assertIs(result.range_summary, canned)
        self.assertIs(result.complete, False)
        self.assertTrue(all(day.figures is not None for day in result.days))


# ---- R12 ----


class R12APlainValue(unittest.TestCase):
    def test_no_public_name_offers_bytes_mean_or_score(self) -> None:
        self.assertEqual(
            sorted(unit.__all__),
            sorted(
                [
                    "ASLEEP_CODES",
                    "AWAKE_CODES",
                    "COMPOSITION_VERSION",
                    "FAILURES",
                    "MEASURE",
                    "RECORD_TYPE",
                    "STAGE_CODES",
                    "SUPPORTED_DERIVATION_VERSIONS",
                    "UNCLASSIFIED_CODES",
                    "SleepDay",
                    "SleepFigures",
                    "SleepRange",
                    "SleepRangeFailure",
                    "compose_sleep_range",
                ]
            ),
        )
        forbidden = re.compile(
            r"byte|digest|sha|watermark|mean|average|avg|ratio|score|encode|decode|serial|json|"
            r"session_list|sessions$|per_session",
            re.IGNORECASE,
        )
        defined = [
            name
            for name, value in vars(unit).items()
            if not name.startswith("_") and getattr(value, "__module__", None) == unit.__name__
        ]
        for name in set(unit.__all__) | set(defined):
            self.assertIsNone(forbidden.search(name), name)
        for cls in (SleepFigures, SleepDay, SleepRange):
            names = [item.name for item in dataclasses.fields(cls)]
            names += [name for name in vars(cls) if not name.startswith("_")]
            for name in names:
                self.assertIsNone(forbidden.search(name), f"{cls.__name__}.{name}")
            fields = {item.name for item in dataclasses.fields(cls)}
            # A slotted dataclass keeps its fields' descriptors here; nothing beyond them is public.
            self.assertEqual(
                [name for name in vars(cls) if not name.startswith("_") and name not in fields], []
            )


# ---- R13 ----


def full_year():
    """366 dates of 40 sessions each, with same-date overlaps, mixed stages, and two cross-date collisions."""
    period = calendar_year_period(2028, date(2029, 1, 1))
    dates = dates_of(period)
    plans = []
    record_id = 1
    for day in dates:
        sessions = []
        base = D.at(day, -4)
        for k in range(40):
            start = base + k * 12 * MIN + (k % 3) * NS
            end = start + 15 * MIN + (k % 7)
            sessions.append(
                simple(
                    record_id,
                    start,
                    end,
                    (start, start + 5 * MIN, (2, 4, 5, 6)[k % 4]),
                    (start + 5 * MIN, start + 9 * MIN, (1, 3, 7)[k % 3]),
                    (start + 8 * MIN, start + 10 * MIN, 0),
                )
            )
            record_id += 1
        plans.append(sessions)
    plans[100][5] = plans[250][7]  # the same session listed on two dates
    last = plans[300][-1]
    plans[300][-1] = dataclasses.replace(
        last, end=plans[301][0].start + 1
    )  # overlaps the next date's first session
    entries = []
    for index, (day, sessions) in enumerate(zip(dates, plans, strict=False)):
        if index % 61 == 7:
            entries.append((no_value(day, NO_VALUE_STATES[index % 5]), ()))
        elif index % 17 == 3:
            entries.append(
                (built(day, sessions, ("quarantined",)), ["refresh-failed"] if index % 2 else [])
            )
        else:
            entries.append((built(day, sessions), ()))
    return period, entries


class R13Scale(Checks):
    def test_full_year_is_composed(self) -> None:
        period, entries = full_year()
        self.assertEqual(len(entries), 366)
        self.assertEqual(sum(len(fixture.sessions) for fixture, _ in entries), 40 * (366 - 6))
        result = self.composed(period, entries)
        withheld = [
            day.local_date
            for day in result.days
            if day.primary_state in VALUED and day.figures is None
        ]
        dates = dates_of(period)
        self.assertEqual(withheld, [dates[100], dates[250], dates[300], dates[301]])
        self.assertEqual(known(result.total).session_count, 40 * (366 - 6 - 4))
        self.assertGreater(known(result.total).mixed_stage_ns, 0)
        self.assertGreater(known(result.total).overlap_ns, 0)
        self.assertFalse(result.complete)


# ---- R14 ----


class HostileHooks:
    """Hostile subclasses: each hook records its call and raises."""

    def __init__(self):
        self.calls: list = []

    def make(self, base: type, hook: str) -> type:
        calls = self.calls

        def explode(*args, **kwargs):
            calls.append((base.__name__, hook))
            raise ValueError(MARKER_TEXT)

        return type(f"Hostile{base.__name__.title()}", (base,), {hook: explode})

    def attribute_hook(self, base: type):
        calls = self.calls

        def explode(instance, name):
            calls.append((base.__name__, name))
            raise ValueError(MARKER_TEXT)

        cls = type(f"Hostile{base.__name__}", (base,), {"__getattribute__": explode})
        return object.__new__(cls)


HOOKS = ("__eq__", "__hash__", "__len__", "__bool__", "__lt__", "__iter__")


class R14FailureBoundary(Checks):
    def test_failures_carry_only_their_name(self) -> None:
        base = marker_arguments()
        result = self.compose(**base)
        self.assertEqual([day.figures is None for day in result.days], [False, True, False])
        cases = failure_cases()
        self.assertEqual({failure for _, _, failure, _ in cases}, {INVALID, UNSUPPORTED, VIOLATED})
        for case, arguments, name, stand_in in cases:
            self.check_three_ways(case, arguments, name, stand_in)

    def test_days_containers_are_refused_before_iteration(self) -> None:
        calls = []

        class RecordingMapping(collections.abc.Mapping):
            def __getitem__(self, key):
                calls.append("getitem")
                raise KeyError(key)

            def __iter__(self):
                calls.append("iter")
                return iter(scenario_inputs()["days"])

            def __len__(self):
                calls.append("len")
                return 1

        class RecordingDict(dict):
            def __iter__(self):
                calls.append("dict iter")
                return super().__iter__()

            def keys(self):
                calls.append("dict keys")
                return super().keys()

        class RecordingText(str):
            def __iter__(self):
                calls.append("text iter")
                return iter(())

        class RecordingBytes(bytes):
            def __iter__(self):
                calls.append("bytes iter")
                return iter(())

        inputs = scenario_inputs()
        day = inputs["days"][3]
        for days in (
            "",
            MARKER_TEXT,
            b"",
            b"\x00",
            bytearray(),
            bytearray(b"x"),
            {},
            {0: day},
            {MARKER_TEXT: day},
            RecordingMapping(),
            RecordingDict(),
            RecordingDict({0: day}),
            types.MappingProxyType({}),
            types.MappingProxyType({0: day}),
            collections.OrderedDict(),
            collections.Counter(),
            collections.ChainMap(),
            RecordingText(""),
            RecordingBytes(b""),
            None,
            day,
        ):
            with self.subTest(type(days).__name__):
                self.refused(INVALID, inputs["period"], days)
        self.assertEqual(calls, [])
        # Other iterables are read, including an empty one.
        self.composed(inputs["period"], [])
        for empty in ((), [], set(), frozenset(), iter(()), (x for x in ()), range(0), {}.keys()):
            with self.subTest(empty=type(empty).__name__):
                self.assertEqual(self.compose(inputs["period"], empty).days, ())
        self.refused(INVALID, inputs["period"], 7)
        self.refused(INVALID, inputs["period"], object())

    def test_caller_raised_exceptions_are_input_invalid(self) -> None:
        inputs = scenario_inputs()
        good = list(inputs["days"])

        def failing_after(count, exception):
            def generate():
                yield from good[:count]
                raise exception

            return generate()

        for payload_kind in ("text", "dict", "subclass"):
            marker = MARKER_TEXT.encode().decode()
            if payload_kind == "text":
                payload = marker
            elif payload_kind == "dict":
                payload = {"synthetic": marker}
            else:
                payload = NamedFailure(FAILURES[1])
                payload.marker = marker
            for kind in (
                ValueError,
                TypeError,
                KeyError,
                RuntimeError,
                AssertionError,
                StopAsyncIteration,
            ):
                for stage in ("iter", "next"):
                    arguments = dict(
                        period=inputs["period"],
                        days=RaisingIterable(lambda k=kind, p=payload: k(p), stage),
                    )
                    with self.subTest(payload=payload_kind, kind=kind.__name__, stage=stage):
                        self.check_failure(self.captured(arguments), arguments, INVALID, (payload,))
                        try:
                            raise ValueError(marker)
                        except ValueError:
                            failure = self.captured(arguments)
                        self.check_failure(failure, arguments, INVALID, (payload,))
            arguments = dict(period=inputs["period"], days=failing_after(3, ValueError(payload)))
            with self.subTest(payload=payload_kind, kind="after three days"):
                self.check_failure(self.captured(arguments), arguments, INVALID, (payload, *good))

        def bad_generator():
            yield good[0]
            raise StopIteration

        self.refused(INVALID, inputs["period"], bad_generator())

    def test_forged_refusals_are_input_invalid(self) -> None:
        inputs = scenario_inputs()
        classes = [
            SleepRangeFailure,
            RangeSummaryFailure,
            SummaryContractFailure,
            derive_sleep_summary.SleepSummaryFailure,
            *private_refusals(),
        ]
        names = FAILURES + (
            "range-period-invalid",
            "range-input-invalid",
            "summary-input-invalid",
            MARKER_TEXT,
        )
        for cls in classes:
            for name in names:
                for stage in ("iter", "next"):
                    with self.subTest(cls=cls.__name__, name=name, stage=stage):
                        try:
                            forged = forged_exception(cls, name)
                        except Unbuildable as reason:
                            self.skipTest(f"cannot forge {reason} without its constructor")
                        days = RaisingIterable(forged, stage)
                        arguments = dict(period=inputs["period"], days=days)
                        self.check_failure(self.captured(arguments), arguments, INVALID)
                        self.assertIs(days.raised, forged)
                        days.raised = None
                        try:
                            raise ValueError(MARKER_TEXT)
                        except ValueError:
                            failure = self.captured(arguments)
                        self.check_failure(failure, arguments, INVALID)
                        self.assertIs(days.raised, forged)
        for name in FAILURES:
            raised = SleepRangeFailure(name)
            self.refused(INVALID, inputs["period"], RaisingIterable(lambda r=raised: r))

    def test_poisoned_exception_subclasses_are_never_inspected(self) -> None:
        inputs = scenario_inputs()
        calls = []
        bases = [SleepRangeFailure, RangeSummaryFailure, *private_refusals()]
        for base in bases:
            for attribute in ("args", "failure", "__str__", "__repr__", "__eq__", "__hash__"):

                def explode(*args, a=attribute):
                    calls.append(a)
                    raise ValueError(MARKER_TEXT)

                try:
                    try:
                        subtype = type("PoisonedFailure", (base,), {})
                    except Exception as error:
                        raise Unbuildable(
                            f"a subclass of {base.__name__}: {type(error).__name__}"
                        ) from None
                    value = forged_exception(subtype, VIOLATED)
                except Unbuildable as reason:
                    with self.subTest(base=base.__name__, attribute=attribute):
                        self.skipTest(f"cannot forge {reason} without its constructor")
                    continue
                setattr(
                    subtype,
                    attribute,
                    explode
                    if attribute in ("__str__", "__repr__", "__eq__", "__hash__")
                    else property(explode),
                )
                with self.subTest(base=base.__name__, attribute=attribute, phase="one"):
                    days = RaisingIterable(value)
                    arguments = dict(period=inputs["period"], days=days)
                    self.check_failure(self.captured(arguments), arguments, INVALID)
                    self.assertIs(days.raised, value)
                with self.subTest(base=base.__name__, attribute=attribute, phase="two"):
                    recorder = Recorder(raised=value)
                    arguments = dict(period=inputs["period"], days=list(inputs["days"]))
                    self.check_failure(self.captured(arguments, recorder), arguments, VIOLATED)
                    self.assertEqual(len(recorder.calls), 1)
        self.assertEqual(calls, [])
        # Caller and dependency exceptions whose str, repr, attribute access, equality, hash, args, and __class__
        # all record and raise: the unit recognises them by exact type alone and runs none of those hooks.

        class CallerBase(BaseException):
            pass

        for base in (
            ValueError,
            CallerBase,
            OSError,
            RangeSummaryFailure,
            SleepRangeFailure,
            KeyError,
            *private_refusals(),
        ):
            try:
                raised = recording_exception(base, calls, MARKER_TEXT)
            except Unbuildable as reason:
                with self.subTest(base=base.__name__):
                    self.skipTest(f"cannot build {reason} without its constructor")
                continue
            days = RaisingIterable(raised)
            arguments = dict(period=inputs["period"], days=days)
            with self.subTest(base=base.__name__, phase="one"):
                failure = self.captured(arguments)
                self.assertEqual(calls, [])
                self.assertIs(days.raised, raised)
                self.check_failure(failure, arguments, INVALID)
            recorder = Recorder(raised=raised)
            arguments = dict(period=inputs["period"], days=list(inputs["days"]))
            with self.subTest(base=base.__name__, phase="two"):
                failure = self.captured(arguments, recorder)
                self.assertEqual(calls, [])
                self.check_failure(failure, arguments, VIOLATED)
                self.assertEqual(len(recorder.calls), 1)

    def test_non_control_base_exceptions_and_groups_are_input_invalid(self) -> None:
        inputs = scenario_inputs()

        class CallerFailure(BaseException):
            pass

        factories = (
            lambda: CallerFailure(MARKER_TEXT),
            lambda: BaseExceptionGroup(MARKER_TEXT, [CallerFailure(MARKER_TEXT)]),
            lambda: ExceptionGroup(MARKER_TEXT, [ValueError(MARKER_TEXT)]),
            lambda: BaseExceptionGroup(MARKER_TEXT, [KeyboardInterrupt(MARKER_TEXT)]),
            lambda: BaseExceptionGroup(MARKER_TEXT, [SystemExit(MARKER_TEXT), GeneratorExit()]),
            lambda: ExceptionGroup(MARKER_TEXT, [SleepRangeFailure(UNSUPPORTED)]),
        )
        for index, factory in enumerate(factories):
            for stage in ("iter", "next"):
                for inside_handler in (False, True):
                    arguments = dict(period=inputs["period"], days=RaisingIterable(factory, stage))
                    with self.subTest(case=index, stage=stage, handler=inside_handler):
                        if inside_handler:
                            try:
                                raise ValueError(MARKER_TEXT)
                            except ValueError:
                                failure = self.captured(arguments)
                        else:
                            failure = self.captured(arguments)
                        self.check_failure(failure, arguments, INVALID)

    def test_process_control_propagates(self) -> None:
        inputs = scenario_inputs()
        for control in (KeyboardInterrupt, SystemExit, GeneratorExit):
            for subtype in (control, type("CallerControl", (control,), {})):
                for source in ("iter", "next", "dependency"):
                    for inside_handler in (False, True):
                        raised = subtype(MARKER_TEXT)
                        if source == "dependency":
                            arguments = dict(period=inputs["period"], days=list(inputs["days"]))
                            stand_in = Recorder(raised=raised)
                        else:
                            arguments = dict(
                                period=inputs["period"],
                                days=RaisingIterable(lambda r=raised: r, source),
                            )
                            stand_in = None

                        def check(
                            stand_in=stand_in, arguments=arguments, subtype=subtype, raised=raised
                        ):
                            with (
                                summarize_replaced(stand_in)
                                if stand_in
                                else contextlib.nullcontext()
                            ):
                                try:
                                    compose_sleep_range(**cast(dict[str, Any], arguments))
                                except BaseException as failure:
                                    self.assertIs(type(failure), subtype)
                                    self.assertIs(failure, raised)
                                else:
                                    self.fail("process control was swallowed")

                        with self.subTest(
                            control=subtype.__name__, source=source, handler=inside_handler
                        ):
                            if inside_handler:
                                try:
                                    raise ValueError(MARKER_TEXT)
                                except ValueError:
                                    check()
                            else:
                                check()

    def test_subclassed_values_are_refused_before_their_hooks_run(self) -> None:
        hooks = HostileHooks()
        fixture = marker_fixtures()[2]
        summary = fixture.summary
        header = summary.header
        position = header.watermark.positions[0]
        period = custom(MARKER_DAY - ONE, MARKER_DAY)

        def hostile(value, hook):
            base = type(value)
            cls = hooks.make(base, hook)
            if base is date:
                return cls(value.year, value.month, value.day)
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
            return cls(value)

        def day_with(summary_value=summary, conditions=None):
            return [
                RangeDay(summary_value, ["refresh-failed"] if conditions is None else conditions)
            ]

        def with_header(**changes):
            return day_with(
                dataclasses.replace(summary, header=dataclasses.replace(header, **changes))
            )

        def with_position(**changes):
            watermark = DataWatermark(
                (dataclasses.replace(position, **changes),), header.watermark.evidence_set_sha256
            )
            return with_header(watermark=watermark)

        placements: list = []
        for hook in HOOKS:
            for name in (
                "contract_version",
                "derivation_version",
                "measure",
                "record_type",
                "processor_version",
                "primary_state",
                "body_sha256",
            ):
                placements.append(
                    (
                        f"header.{name}",
                        period,
                        with_header(**{name: hostile(getattr(header, name), hook)}),
                    )
                )
            placements.append(
                (
                    "header.local_date",
                    period,
                    with_header(local_date=hostile(header.local_date, hook)),
                )
            )
            for name in ("fallback_timezone_identities", "evidence_conditions"):
                values = getattr(header, name) or ("inferred-attribution",)
                placements.append(
                    (f"header.{name}", period, with_header(**{name: hostile(tuple(values), hook)}))
                )
                placements.append(
                    (
                        f"header.{name}[0]",
                        period,
                        with_header(**{name: (hostile(values[0], hook),) + tuple(values[1:])}),
                    )
                )
            placements.append(
                (
                    "header.source_selection_policy",
                    period,
                    with_header(source_selection_policy=hostile(5, hook)),
                )
            )
            for name in (
                "contributing",
                "unresolved",
                "in_conflict",
                "policy_pending",
                "failed",
                "quarantined",
            ):
                coverage = dataclasses.replace(
                    header.coverage, **{name: hostile(getattr(header.coverage, name), hook)}
                )
                placements.append((f"coverage.{name}", period, with_header(coverage=coverage)))
            placements.append(
                (
                    "watermark.positions",
                    period,
                    with_header(
                        watermark=DataWatermark(
                            hostile(header.watermark.positions, hook),
                            header.watermark.evidence_set_sha256,
                        )
                    ),
                )
            )
            placements.append(
                (
                    "watermark.evidence_set_sha256",
                    period,
                    with_header(
                        watermark=DataWatermark(
                            header.watermark.positions,
                            hostile(header.watermark.evidence_set_sha256, hook),
                        )
                    ),
                )
            )
            for name in ("installation_id", "sequence", "receipt_time", "processed_at"):
                placements.append(
                    (
                        f"position.{name}",
                        period,
                        with_position(**{name: hostile(getattr(position, name), hook)}),
                    )
                )
            for name in ("header_bytes", "evidence_bytes", "body_bytes", "summary_sha256"):
                placements.append(
                    (
                        f"summary.{name}",
                        period,
                        day_with(
                            dataclasses.replace(
                                summary, **{name: hostile(getattr(summary, name), hook)}
                            )
                        ),
                    )
                )
            for kind in (list, tuple, set, frozenset):
                placements.append(
                    (
                        f"conditions as {kind.__name__}",
                        period,
                        day_with(conditions=hostile(kind(["refresh-failed"]), hook)),
                    )
                )
            placements.append(
                ("condition", period, day_with(conditions=[hostile("refresh-failed", hook)]))
            )
            placements.append(
                (
                    "period.kind",
                    RangePeriod(hostile("custom", hook), period.first_date, period.last_date),
                    day_with(),
                )
            )
            placements.append(
                (
                    "period.first_date",
                    RangePeriod("custom", hostile(period.first_date, hook), period.last_date),
                    day_with(),
                )
            )
            placements.append(
                (
                    "period.last_date",
                    RangePeriod("custom", period.first_date, hostile(period.last_date, hook)),
                    day_with(),
                )
            )
        for cls in (
            RangeDay,
            HealthSummary,
            SummaryHeader,
            Coverage,
            DataWatermark,
            DeliveryPosition,
            RangePeriod,
        ):
            value = hooks.attribute_hook(cls)
            if cls is RangeDay:
                placements.append(("RangeDay subclass", period, [value]))
            elif cls is HealthSummary:
                placements.append(("HealthSummary subclass", period, day_with(value)))
            elif cls is SummaryHeader:
                placements.append(
                    (
                        "SummaryHeader subclass",
                        period,
                        day_with(dataclasses.replace(summary, header=value)),
                    )
                )
            elif cls is Coverage:
                placements.append(("Coverage subclass", period, with_header(coverage=value)))
            elif cls is DataWatermark:
                placements.append(("DataWatermark subclass", period, with_header(watermark=value)))
            elif cls is DeliveryPosition:
                placements.append(
                    (
                        "DeliveryPosition subclass",
                        period,
                        with_header(
                            watermark=DataWatermark((value,), header.watermark.evidence_set_sha256)
                        ),
                    )
                )
            else:
                placements.append(("RangePeriod subclass", value, day_with()))

        class OtherZone(tzinfo):
            def utcoffset(self, value):
                hooks.calls.append(("tzinfo", "utcoffset"))
                return timedelta(0)

            def dst(self, value):
                hooks.calls.append(("tzinfo", "dst"))
                return timedelta(0)

            def tzname(self, value):
                hooks.calls.append(("tzinfo", "tzname"))
                return "UTC"

        moment = position.receipt_time
        for label, zone in (
            ("another tzinfo class", OtherZone()),
            ("a UTC-equal timezone", timezone(timedelta(0), "UTC")),
            ("an offset", timezone(timedelta(hours=1))),
            ("naive", None),
        ):
            self.assertIsNot(zone, UTC)
            for name in ("receipt_time", "processed_at"):
                placements.append(
                    (
                        f"{name} {label}",
                        period,
                        with_position(**{name: moment.replace(tzinfo=zone)}),
                    )
                )
        exact = [
            ("bool sequence", period, with_position(sequence=True)),
            *[
                (
                    f"bool coverage.{item.name}",
                    period,
                    with_header(
                        coverage=dataclasses.replace(
                            header.coverage,
                            **{item.name: bool(getattr(header.coverage, item.name))},
                        )
                    ),
                )
                for item in dataclasses.fields(Coverage)
            ],
            *[
                (
                    f"float coverage.{item.name}",
                    period,
                    with_header(
                        coverage=dataclasses.replace(
                            header.coverage,
                            **{item.name: float(getattr(header.coverage, item.name))},
                        )
                    ),
                )
                for item in dataclasses.fields(Coverage)
            ],
            *[
                (f"None {name}", period, day_with(dataclasses.replace(summary, **{name: None})))
                for name in ("header_bytes", "evidence_bytes", "summary_sha256")
            ],
            (
                "text body",
                period,
                day_with(dataclasses.replace(summary, body_bytes=summary.body_bytes.decode())),
            ),
            (
                "bytes digest",
                period,
                day_with(dataclasses.replace(summary, summary_sha256=b"0" * 64)),
            ),
            *[
                (f"None header.{name}", period, with_header(**{name: None}))
                for name in (
                    "contract_version",
                    "derivation_version",
                    "measure",
                    "record_type",
                    "local_date",
                    "processor_version",
                    "fallback_timezone_identities",
                    "primary_state",
                    "evidence_conditions",
                    "coverage",
                    "watermark",
                )
            ],
            ("bytes body digest", period, with_header(body_sha256=header.body_sha256.encode())),
            (
                "None evidence digest",
                period,
                with_header(watermark=DataWatermark(header.watermark.positions, cast(Any, None))),
            ),
            *[
                (f"None position.{name}", period, with_position(**{name: None}))
                for name in ("installation_id", "sequence", "receipt_time", "processed_at")
            ],
            (
                "None period kind",
                RangePeriod(cast(Any, None), period.first_date, period.last_date),
                day_with(),
            ),
            (
                "text period date",
                RangePeriod("custom", cast(Any, "2026-03-13"), period.last_date),
                day_with(),
            ),
            (
                "ordinal period date",
                RangePeriod("custom", period.first_date, cast(Any, period.last_date.toordinal())),
                day_with(),
            ),
            ("bool policy", period, with_header(source_selection_policy=True)),
            ("datetime local date", period, with_header(local_date=datetime(2026, 3, 14))),
            ("date receipt time", period, with_position(receipt_time=date(2026, 3, 14))),
            (
                "positions as a list",
                period,
                with_header(
                    watermark=DataWatermark(
                        cast(Any, list(header.watermark.positions)),
                        header.watermark.evidence_set_sha256,
                    )
                ),
            ),
            (
                "conditions as a list in the header",
                period,
                with_header(evidence_conditions=list(header.evidence_conditions)),
            ),
            (
                "bytearray body",
                period,
                day_with(dataclasses.replace(summary, body_bytes=bytearray(summary.body_bytes))),
            ),
            (
                "memoryview header bytes",
                period,
                day_with(
                    dataclasses.replace(summary, header_bytes=memoryview(summary.header_bytes))
                ),
            ),
            (
                "datetime period date",
                RangePeriod("custom", datetime(2026, 3, 13), period.last_date),
                day_with(),
            ),
            ("float policy", period, with_header(source_selection_policy=5.0)),
        ]
        placements += exact
        self.assertGreater(len(placements), 200)
        for label, given_period, days in placements:
            hooks.calls.clear()
            with self.subTest(label):
                arguments = dict(period=given_period, days=days)
                failure = self.captured(arguments)
                self.assertEqual(hooks.calls, [])
                self.check_failure(failure, arguments, INVALID)
        # The unchanged day composes.
        self.compose(period, day_with())

    def test_active_handler_throw_and_exit_contexts_are_discarded(self) -> None:
        base = marker_arguments()
        cases = [
            (case, arguments, name, stand_in)
            for case, arguments, name, stand_in in failure_cases()
            if case
            in (
                "caller raises",
                "bare day",
                "unknown condition",
                "unsupported derivation",
                "class identities",
                "stray body",
                "dependency raises",
            )
        ]
        self.assertEqual(len(cases), 7)
        for case, arguments, name, stand_in in cases:
            with self.subTest(case, context="generator throw"):

                def suspended(arguments=arguments, stand_in=stand_in, name=name):
                    try:
                        yield
                    except ValueError:
                        self.check_failure(self.captured(arguments, stand_in), arguments, name)

                generator = suspended()
                next(generator)
                with self.assertRaises(StopIteration):
                    generator.throw(ValueError(MARKER_TEXT, base["days"]))
            with self.subTest(case, context="__exit__"):

                class ExitCheck:
                    def __init__(self, test, arguments, stand_in, name):
                        self.test, self.arguments = test, arguments
                        self.stand_in, self.name = stand_in, name

                    def __enter__(self):
                        return self

                    def __exit__(self, *exception):
                        test, arguments = self.test, self.arguments
                        test.check_failure(
                            test.captured(arguments, self.stand_in), arguments, self.name
                        )
                        return True

                with ExitCheck(self, arguments, stand_in, name):
                    raise ValueError(MARKER_TEXT, base["days"])
            with self.subTest(case, context="nested handlers"):
                try:
                    raise KeyError(MARKER_TEXT)
                except KeyError:
                    try:
                        raise ValueError(MARKER_RECORD)
                    except ValueError:
                        self.check_failure(self.captured(arguments, stand_in), arguments, name)

    def test_dependency_defects_are_invariant_violated(self) -> None:
        inputs = scenario_inputs()
        real = summarize_range(
            measure=MEASURE, record_type=RECORD_TYPE, period=inputs["period"], days=inputs["days"]
        )

        class SubclassedFailure(RangeSummaryFailure):
            pass

        class CallerFailure(BaseException):
            pass

        class OtherSummary(RangeSummary):
            pass

        marker = {"marker": MARKER_TEXT, "days": inputs["days"]}
        raised = [
            SubclassedFailure("range-input-invalid"),
            construct(SubclassedFailure, (MARKER_TEXT,)),
            ValueError(MARKER_TEXT, marker),
            TypeError(MARKER_TEXT),
            SummaryContractFailure("summary-input-invalid"),
            ExceptionGroup(MARKER_TEXT, [ValueError(MARKER_TEXT)]),
            ExceptionGroup(MARKER_TEXT, [RangeSummaryFailure("range-input-invalid")]),
            BaseExceptionGroup(MARKER_TEXT, [KeyboardInterrupt(MARKER_TEXT)]),
            CallerFailure(MARKER_TEXT, marker),
            StopIteration(MARKER_TEXT),
            SleepRangeFailure(INVALID),
            SleepRangeFailure(UNSUPPORTED),
        ]
        for cls in private_refusals():
            for name in FAILURES:
                try:
                    raised.append(forged_exception(cls, name))
                except Unbuildable as reason:
                    with self.subTest(private=cls.__name__, name=name):
                        self.skipTest(f"cannot forge {reason} without its constructor")
        returned = [
            None,
            {"marker": MARKER_TEXT},
            (real,),
            dataclasses.astuple(real),
            "range",
            OtherSummary(
                **{field.name: getattr(real, field.name) for field in dataclasses.fields(real)}
            ),
            types.SimpleNamespace(
                **{item.name: getattr(real, item.name) for item in dataclasses.fields(real)}
            ),
        ]
        stand_ins = [(f"raises {type(item).__name__}", Recorder(raised=item)) for item in raised]
        stand_ins += [
            (f"returns {type(item).__name__}", Recorder(returned=item)) for item in returned
        ]
        for label, stand_in in stand_ins:
            for inside_handler in (False, True):
                arguments = dict(period=inputs["period"], days=list(inputs["days"]))
                with self.subTest(label, handler=inside_handler):
                    stand_in.calls.clear()
                    if inside_handler:
                        try:
                            raise ValueError(MARKER_TEXT)
                        except ValueError:
                            failure = self.captured(arguments, stand_in)
                    else:
                        failure = self.captured(arguments, stand_in)
                    self.check_failure(failure, arguments, VIOLATED, (marker,))
                    self.assertEqual(len(stand_in.calls), 1)
        # An unexpected exception in the unit's own reading, after the checks: R7 names hashlib.sha256 for the
        # body digest, so the suite makes it raise, but only when the unit's own module calls it: any other caller,
        # including a dependency, gets the real digest. If it raised, the failure must be the clean invariant
        # failure; a normal return, even an equal one, fails. A unit that bound it at import is not reached, and
        # composes as usual.
        expected = self.compose(inputs["period"], inputs["days"])
        # The range dependency is not exposed to the failing digest: it returns its genuine result, computed first.
        genuine = summarize_range(
            measure=MEASURE,
            record_type=RECORD_TYPE,
            period=inputs["period"],
            days=[
                RangeDay(day.summary, tuple(day.publication_conditions)) for day in inputs["days"]
            ],
        )
        real_sha256 = hashlib.sha256

        fired: list = []

        def failing_sha256(*args, **kwargs):
            if sys._getframe(1).f_globals.get("__name__") != unit.__name__:
                return real_sha256(*args, **kwargs)
            fired.append(1)
            raise ValueError(MARKER_TEXT, marker)

        for inside_handler in (False, True):
            arguments = dict(period=inputs["period"], days=list(inputs["days"]))
            with (
                self.subTest("the unit's own digest raises", handler=inside_handler),
                summarize_replaced(Recorder(returned=genuine)),
            ):
                cast(Any, hashlib).sha256 = failing_sha256
                fired.clear()
                failure = result = None
                try:
                    if inside_handler:
                        try:
                            raise ValueError(MARKER_TEXT)
                        except ValueError:
                            try:
                                result = compose_sleep_range(**cast(dict[str, Any], arguments))
                            except SleepRangeFailure as caught:
                                failure = caught
                    else:
                        try:
                            result = compose_sleep_range(**cast(dict[str, Any], arguments))
                        except SleepRangeFailure as caught:
                            failure = caught
                finally:
                    hashlib.sha256 = real_sha256
                if fired:
                    self.assertIsNone(result, "the injected digest fault was swallowed")
                    self.assertIsNotNone(failure, "the injected digest fault was swallowed")
                    self.check_failure(known(failure), arguments, VIOLATED, (marker,))
                else:
                    self.assertIsNone(failure)
                    self.assertEqual(result, expected)
        # Restored, the same input composes.
        self.compose(inputs["period"], inputs["days"])

    def test_failure_precedence_is_pinned(self) -> None:
        inputs = scenario_inputs()
        period = custom(DAY - 2 * ONE, DAY + 2 * ONE)
        measured = built(DAY - ONE, [night_on(DAY - ONE, 1)])
        unsupported = forged(built(DAY, [night_on(DAY, 2)]).summary, derivation_version=DERIVE_V2)
        malformed = forged(measured.summary, known(measured.summary.body_bytes) + b" ")
        stray = forged(no_value(DAY + ONE, "missing").summary, measured.summary.body_bytes)
        # A phase-one fault comes first: the dependency is never called, even when it would fail.
        for stand_in in (
            Recorder(raised=ValueError(MARKER_TEXT)),
            Recorder(returned=None),
            Recorder(raised=RangeSummaryFailure("range-input-invalid")),
        ):
            for days in (
                [RangeDay(measured.summary, "refresh-failed")],
                [RangeDay(unsupported, []), RangeDay(measured.summary, cast(Any, [3]))],
                [RangeDay(malformed, []), (unsupported, [])],
                RaisingIterable(lambda: ValueError(MARKER_TEXT)),
            ):
                with self.subTest(days=type(days).__name__):
                    with summarize_replaced(stand_in):
                        self.refused(INVALID, period, days)
                    self.assertEqual(stand_in.calls, [])
        # A later day's phase-one fault precedes an earlier day's unsupported version or malformed body.
        late = forged(
            built(DAY + 2 * ONE, [night_on(DAY + 2 * ONE, 3)]).summary,
            local_date=datetime(2026, 1, 18),
        )
        self.refused(INVALID, period, [RangeDay(unsupported, []), RangeDay(late, [])])
        self.refused(INVALID, period, [RangeDay(malformed, []), RangeDay(late, [])])
        # The range dependency's refusal precedes an unsupported version and a malformed body.
        self.refused(INVALID, period, [RangeDay(unsupported, []), RangeDay(measured.summary, [])])
        self.refused(INVALID, period, [RangeDay(malformed, ["stale"]), RangeDay(unsupported, [])])
        # Its defect precedes them too.
        for days in ([RangeDay(unsupported, [])], [RangeDay(malformed, [])]):
            with summarize_replaced(Recorder(raised=ValueError(MARKER_TEXT))):
                self.refused(VIOLATED, period, days)
            with summarize_replaced(Recorder(returned=None)):
                self.refused(VIOLATED, period, days)
        # An unsupported version precedes every body check, on any day.
        self.refused(UNSUPPORTED, period, [RangeDay(malformed, []), RangeDay(unsupported, [])])
        self.refused(
            UNSUPPORTED,
            period,
            [RangeDay(measured.summary, []), RangeDay(unsupported, []), RangeDay(stray, [])],
        )
        self.refused(INVALID, period, [RangeDay(malformed, []), RangeDay(stray, [])])
        self.composed(inputs["period"], [])

    def test_named_failures_are_the_module_constants(self) -> None:
        period = custom(DAY - ONE, DAY + ONE)
        fixture = built(DAY, [night_on(DAY, 1)])
        steps = summary_contract.build_summary(
            measure="daily-steps",
            record_type="steps",
            local_date=DAY,
            derivation_version="derive-daily-steps@1",
            processor_version="interpret-steps@1",
            source_selection_policy=None,
            evidence=(),
            reported_conditions=(),
            positions=POSITIONS,
            body=None,
        )
        cases = [
            (INVALID, RangePeriod("last-7-dates", DAY, DAY), range_days([fixture]), None),
            (INVALID, period, [RangeDay(steps, [])], None),
            (
                INVALID,
                period,
                [RangeDay(forged(fixture.summary, known(fixture.summary.body_bytes) + b" "), [])],
                None,
            ),
            (INVALID, period, "", None),
            (
                UNSUPPORTED,
                period,
                [RangeDay(forged(fixture.summary, derivation_version=DERIVE_V2), [])],
                None,
            ),
            (VIOLATED, period, range_days([fixture]), Recorder(raised=ValueError(MARKER_TEXT))),
        ]
        for name, given_period, days, stand_in in cases:
            for inside_handler in (False, True):
                with self.subTest(name, handler=inside_handler, period=given_period.kind):
                    arguments = dict(period=given_period, days=days)
                    if inside_handler:
                        try:
                            raise ValueError(MARKER_TEXT)
                        except ValueError:
                            failure = self.captured(arguments, stand_in)
                    else:
                        failure = self.captured(arguments, stand_in)
                    self.check_failure(failure, arguments, name)
                    self.assertTrue(any(failure.failure is item for item in FAILURES))
                    self.assertIs(type(failure.failure), str)
                    # Each call raises a fresh failure: a second call's failure is another object.
                    again = self.captured(dict(arguments), stand_in)
                    self.assertIsNot(again, failure)
                    self.check_failure(again, arguments, name)


if __name__ == "__main__":
    unittest.main()
