"""Acceptance tests for `compose-steps-range@1`.

Requirement numbers refer to `packs/compose-steps-range-1.spec.md`. Every input is synthetic. Ordinary daily
summaries are built by the published `derive_daily_steps.derive_daily_steps` from synthetic Steps revisions that the
published `interpret` writes with `interpret_steps.PROCESSOR`. Edge cases, other derivation versions, and many-date
ranges are built with the published `summary_contract.build_summary` from bodies this file encodes; bodies that
`build_summary` itself refuses are put in place with `dataclasses.replace`, with a matching digest unless the test is
about the digest. Some days pass through `summary_contract.decode_summary`, as a store read would. Every fixture
checks that the published units gave it the state, conditions, coverage, and body it asked for. Expected results come
from a model in this file that works from each fixture's own facts, never from the unit's output. Marker values prove
that failures, tracebacks, and reprs carry no input.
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
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from importlib.resources import files as resource_files
from pathlib import Path
from typing import Any, cast
from unittest import mock
from zoneinfo import ZoneInfo

from activity_tracker_portal import compose_steps_range as module
from activity_tracker_portal import (
    derive_daily_steps,
    interpret_steps,
    range_summary_contract,
    summary_contract,
)
from activity_tracker_portal.compose_steps_range import (
    COMPOSITION_VERSION,
    DAILY_STEPS_MAX,
    FAILURES,
    MEASURE,
    RECORD_TYPE,
    SUPPORTED_DERIVATION_VERSIONS,
    StepsDay,
    StepsRange,
    StepsRangeFailure,
    compose_steps_range,
)
from activity_tracker_portal.derive_daily_steps import StepsEvidence, StepsOutcome, StepsRevision
from activity_tracker_portal.interpret_source_projection import (
    CanonicalRevision,
    ProcessingInput,
    interpret,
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
)
from activity_tracker_portal.summary_contract import (
    Coverage,
    DataWatermark,
    DeliveryPosition,
    EvidenceEntry,
    HealthSummary,
    SummaryHeader,
    build_summary,
    decode_summary,
)

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
CONTRACT = json.loads(
    (ROOT / "governance/scopes/compose-steps-range.1.json").read_text(encoding="utf-8")
)
EFFECTS = json.loads(
    (ROOT / "packs/compose-steps-range-1.effects.json").read_text(encoding="utf-8")
)
SCOPE_MAP = (ROOT / "docs/governance/scope-map.md").read_text(encoding="utf-8")

INVALID = "steps-range-input-invalid"
UNSUPPORTED = "steps-range-derivation-unsupported"
INVARIANT = "steps-range-invariant-violated"
V1 = "compose-steps-range@1"
DERIVE_V1 = "derive-daily-steps@1"
RANGE_V1 = "range-summary-contract@1"
SUMMARY_V1 = "summary-contract@1"
PV = "interpret-steps@1"
SAFE = 2**53 - 1
IST = timezone(timedelta(hours=5, minutes=30))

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
EVIDENCE_NAMES = (
    "classification-conflict",
    "duplicate-grouped",
    "equal-time-conflict",
    "inferred-attribution",
    "selection-unresolved",
    "source-conflict",
    "unallocatable-interval",
)
UNRESOLVED_REPORTED = frozenset(
    {
        "classification-conflict",
        "equal-time-conflict",
        "selection-unresolved",
        "unallocatable-interval",
    }
)
COMPUTED = frozenset({"inferred-attribution", "source-conflict"})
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
COVERAGE_FIELDS = (
    "contributing",
    "unresolved",
    "in_conflict",
    "policy_pending",
    "failed",
    "quarantined",
)
RANGE_FIELDS = ["composition_version", "range_summary", "days", "total_steps"]
DAY_FIELDS = [
    "local_date",
    "primary_state",
    "evidence_conditions",
    "publication_conditions",
    "steps",
]

HC = "health-connect"
ORIGIN_A = "org.synthetic.alpha"
ORIGIN_B = "org.synthetic.beta"
SDK = "androidx.health.connect:connect-client:1.1.0"
LMT_TEXT = "2026-01-15T09:00:00Z"
LMT = datetime(2026, 1, 15, 9, tzinfo=UTC)
FALLBACK = 'fallback-timezone:[["policy-a"],"2025b"]'
RECEIPT = datetime(2026, 1, 15, 22, 0, 0, 123456, tzinfo=UTC)
POSITIONS = (
    DeliveryPosition(
        "installation-b",
        9,
        datetime(2026, 1, 16, 3, 0, 0, 250_000, tzinfo=IST),
        datetime(2026, 1, 16, 3, 0, 2, tzinfo=IST),
    ),
    DeliveryPosition(
        "installation-a",
        41,
        datetime(2026, 1, 15, 22, tzinfo=UTC),
        datetime(2026, 1, 15, 22, 0, 3, tzinfo=UTC),
    ),
)
D0 = date(2026, 1, 10)

# Markers: no failure, traceback, or repr may show them. The digits are spelled with separators in this file, so a
# source line shown in a traceback never contains them.
MARKER_TEXT = "synthetic-steps-range-private-marker"
MARKER_DATE = date(1987, 6, 5)
MARKER_STEPS = 7_314_159
MARKER_ID = 8_314_159_265
MARKER_INSTALLATION = "installation-marker-" + str(27_182_818)
MARKER_DERIVATION = "derive-marker-steps@" + str(MARKER_STEPS)
MARKER_PROCESSOR = "interpret-marker@" + str(27_182_818)
MARKER_TEXTS = (
    MARKER_TEXT,
    "1987-06-05",
    "1987, 6, 5",
    str(MARKER_STEPS),
    str(MARKER_ID)[:7],
    str(27_182_818),
    "installation-marker",
)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def steps_body(total: int) -> bytes:
    """The body derive-daily-steps@1 writes for a total, encoded here: RFC 8785 of {"steps": total}."""
    return b'{"steps":' + str(total).encode("ascii") + b"}"


# ---- Synthetic Steps records, interpreted and derived by the published units ----


@dataclasses.dataclass(frozen=True)
class Rec:
    """One Steps Source Record: UTC instants, a count, an origin, and the store state `evidence_of` gives it."""

    record_id: int
    start: str
    end: str
    count: int
    origin: str = ORIGIN_A
    state: str = "revision"


def projection_bytes(r: Rec) -> bytes:
    projection = {
        "record_type": "steps",
        "projection_schema_version": 1,
        "projection_implementation_version": "0.1.0-synthetic",
        "sdk_version": SDK,
        "provider_version": "synthetic-provider-1",
        "metadata": {
            "id": f"synthetic-steps-{r.record_id}",
            "data_origin": {"package_name": r.origin},
            "last_modified_time": LMT_TEXT,
            "client_record_version": "0",
            "recording_method": 0,
        },
        "record": {
            "start_time": r.start,
            "start_zone_offset": "+00:00",
            "end_time": r.end,
            "end_zone_offset": "+00:00",
            "count": r.count,
        },
    }
    return json.dumps(projection, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


@functools.cache
def revision_of(r: Rec) -> StepsRevision:
    """The record's Canonical Revision, written by the published processor."""
    data = projection_bytes(r)
    selection, outcome = r.record_id * 10 + 1, r.record_id * 10 + 2
    item = ProcessingInput(
        HC,
        r.origin,
        "steps",
        f"synthetic-steps-{r.record_id}",
        r.record_id,
        selection,
        selection + 3,
        sha(data),
        LMT,
        1,
        data,
    )
    result = interpret(item, interpret_steps.PROCESSOR, [])  # ty: ignore[invalid-argument-type]  # Frozen processor attributes satisfy the protocol read-only use at runtime.
    assert type(result) is CanonicalRevision, result
    return StepsRevision(
        outcome,
        selection,
        result.processor_version,
        result.policy_identity,
        result.header_bytes,
        result.body_bytes,
    )


def evidence_of(r: Rec) -> StepsEvidence:
    revision = revision_of(r)
    later_selection, later_outcome = r.record_id * 10 + 5, r.record_id * 10 + 6
    if r.state == "revision":
        outcome = StepsOutcome(revision.outcome_id, "revision", PV, revision.policy_identity)
        return StepsEvidence(
            r.record_id, HC, r.origin, revision.selection_id, "projection", outcome, False, revision
        )
    if r.state in ("quarantine", "policy-pending", "unmodeled"):
        outcome = StepsOutcome(later_outcome, r.state, PV, "none")
        return StepsEvidence(
            r.record_id, HC, r.origin, later_selection, "projection", outcome, False, revision
        )
    if r.state == "failed":
        return StepsEvidence(
            r.record_id, HC, r.origin, later_selection, "projection", None, True, revision
        )
    assert r.state == "conflict", r.state
    return StepsEvidence(
        r.record_id, HC, r.origin, later_selection, "conflict", None, False, revision
    )


DERIVED_KINDS = (
    "measured",
    "partial-failed",
    "partial-crossing",
    "partial-overlap",
    "missing",
    "unresolved",
    "quarantined",
    "policy-pending",
    "failed",
    "conflict",
)


def derived_plan(kind: str, day: date, counts: tuple[int, int, int]):
    """The records of a derived day, and the state, conditions, coverage, and total the model expects of them."""
    a, b, c = counts
    base = (day.toordinal() - 730_000) * 10

    def at(clock: str, on: date = day) -> str:
        return f"{on.isoformat()}T{clock}:00Z"

    first = Rec(base + 1, at("08:00"), at("08:30"), a)
    if kind == "measured":
        return (
            [first, Rec(base + 2, at("09:00"), at("09:30"), b)],
            "measured",
            (),
            (2, 0, 0, 0, 0, 0),
            a + b,
        )
    if kind == "partial-failed":
        return (
            [first, Rec(base + 2, at("09:00"), at("09:30"), b, state="failed")],
            "partial",
            (),
            (1, 0, 0, 0, 1, 0),
            a,
        )
    if kind == "partial-crossing":
        crossing = Rec(base + 2, at("23:00"), at("01:00", day + timedelta(days=1)), b)
        return [first, crossing], "partial", ("unallocatable-interval",), (1, 1, 0, 0, 0, 0), a
    if kind == "partial-overlap":
        return (
            [
                first,
                Rec(base + 2, at("10:00"), at("10:30"), b),
                Rec(base + 3, at("10:15"), at("10:45"), c),
            ],
            "partial",
            ("unallocatable-interval",),
            (1, 2, 0, 0, 0, 0),
            a,
        )
    if kind == "missing":
        return [], "missing", (), (0, 0, 0, 0, 0, 0), None
    if kind == "unresolved":
        return (
            [first, Rec(base + 2, at("09:00"), at("09:30"), b, ORIGIN_B)],
            "unresolved",
            ("selection-unresolved",),
            (0, 2, 0, 0, 0, 0),
            None,
        )
    if kind == "quarantined":
        return (
            [dataclasses.replace(first, state="quarantine")],
            "quarantined",
            (),
            (0, 0, 0, 0, 0, 1),
            None,
        )
    if kind == "policy-pending":
        return (
            [dataclasses.replace(first, state="policy-pending")],
            "policy-pending",
            (),
            (0, 0, 0, 1, 0, 0),
            None,
        )
    if kind == "failed":
        return [dataclasses.replace(first, state="failed")], "failed", (), (0, 0, 0, 0, 1, 0), None
    assert kind == "conflict", kind
    return (
        [dataclasses.replace(first, state="conflict")],
        "unresolved",
        ("source-conflict",),
        (0, 0, 1, 0, 0, 0),
        None,
    )


@dataclasses.dataclass(frozen=True)
class Facts:
    """What the fixture asked for, which the model reads: never the unit's output."""

    local_date: date
    state: str
    conditions: tuple[str, ...]
    coverage: tuple[int, ...]
    processor: str
    derivation: str
    steps: int | None


@dataclasses.dataclass(frozen=True)
class Given:
    """A daily summary, the facts it was built from, and the publication conditions the caller attaches."""

    summary: HealthSummary
    facts: Facts
    publication: Any = ()

    def day(self) -> RangeDay:
        return RangeDay(self.summary, self.publication)

    def attached(self, publication) -> Given:
        return dataclasses.replace(self, publication=publication)


def coverage_of(header: SummaryHeader) -> tuple[int, ...]:
    return tuple(getattr(header.coverage, name) for name in COVERAGE_FIELDS)


@functools.cache
def derived(kind: str, day: date, counts: tuple[int, int, int] = (4321, 17, 9)) -> Given:
    """A daily summary from the published derive-daily-steps@1, checked against the plan."""
    recs, state, conditions, coverage, steps = derived_plan(kind, day, counts)
    summary = derive_daily_steps.derive_daily_steps(
        local_date=day,
        processor_version=PV,
        evidence=[evidence_of(r) for r in recs],
        policies=[],
        positions=POSITIONS,
    )
    header = summary.header
    got = (
        header.primary_state,
        header.evidence_conditions,
        coverage_of(header),
        summary.body_bytes,
    )
    if got != (state, conditions, coverage, None if steps is None else steps_body(steps)):
        raise AssertionError(f"derived fixture {kind} gave {got[:3]}")
    return Given(summary, Facts(day, state, conditions, coverage, PV, DERIVE_V1, steps))


# ---- Daily summaries built with summary_contract.build_summary ----

# Which of outcome_id, processor_version, policy_identity each standing carries (summary-contract@1 R5).
CARRIES = {
    "contributing": (True, True, True),
    "unresolved": (True, True, True),
    "in-conflict": (False, False, False),
    "policy-pending": (True, True, True),
    "failed": (False, True, False),
    "quarantined": (True, True, True),
}
STATE_EVIDENCE = {
    "measured": ("contributing", "contributing"),
    "partial": ("contributing", "contributing", "unresolved"),
    "missing": (),
    "failed": ("failed",),
    "quarantined": ("quarantined",),
    "policy-pending": ("policy-pending",),
    "unresolved": ("unresolved",),
}
NO_VALUE_CONDITIONS = UNRESOLVED_REPORTED | {"source-conflict"}
ALLOWED_CONDITIONS = {
    "measured": frozenset({"duplicate-grouped", "inferred-attribution"}),
    "partial": frozenset(EVIDENCE_NAMES),
    "missing": frozenset(),
    "failed": NO_VALUE_CONDITIONS,
    "quarantined": NO_VALUE_CONDITIONS,
    "policy-pending": NO_VALUE_CONDITIONS,
    "unresolved": NO_VALUE_CONDITIONS,
}


@dataclasses.dataclass(frozen=True)
class DaySpec:
    """The facts of one synthetic daily summary. `body` replaces the encoded `{"steps":steps}` of a valued day."""

    local_date: date
    state: str = "measured"
    conditions: frozenset = frozenset()
    publication: tuple = ()
    steps: int = 1
    extra: tuple = ()
    processor: str = PV
    derivation: str = DERIVE_V1
    measure: str = "daily-steps"
    record_type: str = "steps"
    first_id: int = 1
    installation: str = "installation-a"
    body: bytes | None = None


def standings_of(spec: DaySpec) -> list[str]:
    standings = list(STATE_EVIDENCE[spec.state]) + list(spec.extra)
    if spec.conditions & UNRESOLVED_REPORTED and "unresolved" not in standings:
        standings.append("unresolved")
    if "source-conflict" in spec.conditions:
        standings.append("in-conflict")
    return standings


@functools.cache
def built(spec: DaySpec) -> Given:
    entries = []
    inferred = "inferred-attribution" in spec.conditions
    for index, standing in enumerate(standings_of(spec)):
        has_outcome, has_processor, has_policy = CARRIES[standing]
        policy = FALLBACK if inferred and standing == "contributing" and not entries else "none"
        record_id = spec.first_id + index
        entries.append(
            EvidenceEntry(
                record_id,
                record_id + 500,
                record_id + 9000 if has_outcome else None,
                standing,
                spec.processor if has_processor else None,
                policy if has_policy else None,
            )
        )
    valued = spec.state in VALUED
    body = (steps_body(spec.steps) if spec.body is None else spec.body) if valued else None
    summary = build_summary(
        measure=spec.measure,
        record_type=spec.record_type,
        local_date=spec.local_date,
        derivation_version=spec.derivation,
        processor_version=spec.processor,
        source_selection_policy=None,
        evidence=tuple(entries),
        reported_conditions=tuple(sorted(spec.conditions - COMPUTED)),
        positions=(
            DeliveryPosition(spec.installation, 41, RECEIPT, RECEIPT + timedelta(seconds=3)),
        ),
        body=body,
    )
    # The fixture checks itself against the published unit before any test relies on it.
    if summary.header.primary_state != spec.state or set(summary.header.evidence_conditions) != set(
        spec.conditions
    ):
        raise AssertionError(
            f"fixture gave {summary.header.primary_state} {summary.header.evidence_conditions}"
        )
    standings = standings_of(spec)
    coverage = tuple(standings.count(standing) for standing in STANDING_NAMES)
    assert coverage_of(summary.header) == coverage
    facts = Facts(
        spec.local_date,
        spec.state,
        tuple(sorted(spec.conditions)),
        coverage,
        spec.processor,
        spec.derivation,
        spec.steps if valued else None,
    )
    return Given(summary, facts, spec.publication)


def decoded(given: Given) -> Given:
    """The same summary read back from its bytes, as a store read would return it."""
    s = given.summary
    again = decode_summary(s.header_bytes, s.evidence_bytes, s.body_bytes)
    assert again == s
    return dataclasses.replace(given, summary=again)


def with_header(given: Given, **changes) -> Given:
    s = given.summary
    return dataclasses.replace(
        given, summary=dataclasses.replace(s, header=dataclasses.replace(s.header, **changes))
    )


def with_summary(given: Given, **changes) -> Given:
    return dataclasses.replace(given, summary=dataclasses.replace(given.summary, **changes))


def rebodied(given: Given, body: bytes | None, digest: bool = True) -> Given:
    """Other body bytes in place, by hand; with `digest`, the header's body_sha256 follows them."""
    changed = with_summary(given, body_bytes=body)
    return (
        with_header(changed, body_sha256=None if body is None else sha(body)) if digest else changed
    )


def custom(first: date, last: date) -> RangePeriod:
    return RangePeriod("custom", first, last)


def dates_from(first: date, count: int) -> list[date]:
    return [date.fromordinal(first.toordinal() + k) for k in range(count)]


PROCESSORS = (PV, "interpret-steps@2", "interpret-steps@10")


def random_givens(
    rng: random.Random, dates, density: float = 0.75, big: bool = False
) -> list[Given]:
    out = []
    for index, day in enumerate(dates):
        if rng.random() > density:
            continue
        publication = tuple(rng.sample(PUBLICATION_NAMES, rng.choice((0, 0, 0, 1, 2))))
        if rng.random() < 0.25:
            counts = (rng.randint(1, 50_000), rng.randint(1, 50_000), rng.randint(1, 50_000))
            given = derived(rng.choice(DERIVED_KINDS), day, counts)
        else:
            state = rng.choice(STATE_NAMES)
            conditions = frozenset(
                name for name in sorted(ALLOWED_CONDITIONS[state]) if rng.random() < 0.3
            )
            steps = rng.choice(
                (
                    rng.randint(1, 30_000),
                    rng.randint(1, 10**6),
                    rng.randint(SAFE - 10**6, SAFE) if big else rng.randint(1, 9),
                )
            )
            given = built(
                DaySpec(
                    day,
                    state,
                    conditions,
                    steps=steps,
                    processor=rng.choice(PROCESSORS),
                    first_id=1 + 10 * index,
                )
            )
        if rng.random() < 0.2:
            given = decoded(given)
        out.append(given.attached(publication))
    return out


# ---- The model (R5, R8-R11) ----


def model_dates(first: date, last: date) -> tuple[date, ...]:
    return tuple(date.fromordinal(n) for n in range(first.toordinal(), last.toordinal() + 1))


def expected_range_summary(period: RangePeriod, givens) -> RangeSummary:
    """range-summary-contract@1 R10-R13 over the fixtures' own facts."""
    dates = model_dates(period.first_date, period.last_date)
    facts = [given.facts for given in givens]
    publications = [set(given.publication) for given in givens]
    present = {f.local_date for f in facts}
    absent = tuple(day for day in dates if day not in present)
    return RangeSummary(
        contract_version=RANGE_V1,
        measure="daily-steps",
        record_type="steps",
        period=period,
        date_count=len(dates),
        valued_dates=tuple(f.local_date for f in facts if f.state in VALUED),
        absent_dates=absent,
        primary_state_counts=tuple(
            (name, sum(1 for f in facts if f.state == name)) for name in STATE_NAMES
        ),
        evidence_condition_counts=tuple(
            (name, sum(1 for f in facts if name in f.conditions)) for name in EVIDENCE_NAMES
        ),
        publication_condition_counts=tuple(
            (name, sum(1 for p in publications if name in p)) for name in PUBLICATION_NAMES
        ),
        coverage=Coverage(*(sum(f.coverage[k] for f in facts) for k in range(6))),
        processor_versions=tuple(sorted({f.processor for f in facts})),
        derivation_versions=tuple(sorted({f.derivation for f in facts})),
        complete=not absent
        and all(f.state == "measured" and not p for f, p in zip(facts, publications, strict=True)),
    )


def expected_days(givens) -> list[tuple]:
    out = []
    for given in givens:
        f = given.facts
        publication = set(given.publication)
        out.append(
            (
                f.local_date,
                f.state,
                f.conditions,
                tuple(name for name in PUBLICATION_NAMES if name in publication),
                f.steps if f.state in VALUED else None,
            )
        )
    return out


def expected_total(givens):
    totals = [given.facts.steps for given in givens if given.facts.state in VALUED]
    return sum(totals) if totals else None


# ---- Stand-ins and hostile inputs ----


@contextlib.contextmanager
def summarize_replaced(behaviour=None):
    """Replace range_summary_contract.summarize_range, through its module. Each call's keyword arguments are kept;
    without a behaviour the stand-in calls the real operation."""
    real = range_summary_contract.summarize_range
    calls = []

    def stand_in(**kwargs):
        calls.append(kwargs)
        if behaviour is None:
            return real(**kwargs)
        return behaviour(real, kwargs)

    with mock.patch.object(range_summary_contract, "summarize_range", stand_in):
        yield calls


# The base exception descriptors themselves, so a class's own `args` or `__traceback__` never intervenes.
_BASE_ARGS: Any = BaseException.__dict__["args"]
_BASE_TRACEBACK: Any = BaseException.__dict__["__traceback__"]


def raising(factory):
    """A stand-in behaviour that raises the object `factory()` prepares now, from inside a handler for an exception
    that carries the caller's input and a marker. It records each object it raises, so the suite can check that the
    stand-in, and nothing else, raised the prepared object."""
    return _Raising(factory())


class _Raising:
    """The stand-in behaviour `raising` returns: it raises its one prepared object and records each raise."""

    def __init__(self, prepared: BaseException) -> None:
        self.prepared = prepared
        self.raised: list[BaseException] = []

    def __call__(self, real, kwargs):
        try:
            raise ValueError(MARKER_TEXT, kwargs)
        except ValueError:
            _BASE_TRACEBACK.__set__(self.prepared, None)
            self.raised.append(self.prepared)
            raise self.prepared  # noqa: B904 - raised inside the handler on purpose, so it carries a marker context


def returning(factory):
    def behaviour(real, kwargs):
        return factory(real(**kwargs))

    return behaviour


# ---- This unit's own source (Interface; Decision 1) ----

PACKAGE = "activity_tracker_portal"
UNIT_MODULE = PACKAGE + ".compose_steps_range"
UNIT_SOURCE = ROOT / "src" / PACKAGE / "compose_steps_range.py"
# The package modules this unit may import (Interface): its three declared dependencies, and itself.
_ALLOWED_MODULES = frozenset(
    {
        PACKAGE + "." + name
        for name in ("range_summary_contract", "derive_daily_steps", "summary_contract")
    }
    | {UNIT_MODULE}
)
_BUILTIN_NAMES = ("__import__", "getattr", "hasattr", "setattr", "delattr", "vars")
_UNCERTAIN = ("uncertain",)
_OTHER = ("other",)
_IMPORT_MODULE = ("import_module",)
_IMPORTLIB = ("importlib",)
_BUILTINS = ("builtins",)


def _builtin(name: str) -> tuple:
    return ("builtin", name)


def _private_path(text: str) -> bool:
    return any(part.startswith("_") for part in text.split(".") if part)


def _project(path: str | None) -> bool:
    return bool(path) and cast(str, path).split(".")[0] == PACKAGE


def _resolve_relative(name: str, package: str) -> str | None:
    level = len(name) - len(name.lstrip("."))
    bits = package.rsplit(".", level - 1)
    if len(bits) < level or not bits[0]:
        return None
    rest = name[level:]
    return bits[0] + ("." + rest if rest else "")


def _bound_names(target: ast.AST) -> list[str]:
    """The names an assignment, `for`, `with`, or `del` target binds: Names reached through Tuple, List, and Starred
    only. An Attribute or Subscript target binds no name."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        return [name for item in target.elts for name in _bound_names(item)]
    if isinstance(target, ast.Starred):
        return _bound_names(target.value)
    return []


def _bindings(tree: ast.AST) -> dict[str, list]:
    """Every binding of every name in the file, whatever its scope: ("module", path), importlib, builtins,
    import_module, ("builtin", name), ("expr", value) for a simple assignment, or ("other",) for anything else."""
    found: dict[str, list] = {}

    def bind(name: str, value: tuple) -> None:
        found.setdefault(name, []).append(value)

    def bind_targets(target: ast.AST) -> None:
        for name in _bound_names(target):
            bind(name, _OTHER)

    def imported(path: str) -> tuple:
        if path.split(".")[0] == PACKAGE:
            return ("module", path)
        if path == "importlib":
            return _IMPORTLIB
        if path == "builtins":
            return _BUILTINS
        return _OTHER

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    bind(alias.asname, imported(alias.name))
                else:
                    top = alias.name.split(".")[0]
                    bind(top, imported(top))
        elif isinstance(node, ast.ImportFrom):
            package = (
                (PACKAGE + ("." + node.module if node.module else ""))
                if node.level == 1
                else (node.module or "")
                if node.level == 0
                else None
            )
            for alias in node.names:
                if alias.name == "*":
                    continue
                name = alias.asname or alias.name
                if package == PACKAGE:
                    bind(name, ("module", PACKAGE + "." + alias.name))
                elif package == "importlib" and alias.name == "import_module":
                    bind(name, _IMPORT_MODULE)
                elif package == "builtins" and alias.name in _BUILTIN_NAMES:
                    bind(name, _builtin(alias.name))
                else:
                    bind(name, _OTHER)
        elif isinstance(node, ast.Assign):
            simple = all(isinstance(target, ast.Name) for target in node.targets)
            for target in node.targets:
                if simple and isinstance(target, ast.Name):
                    bind(target.id, ("expr", node.value))
                else:
                    bind_targets(target)
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.value is not None:
                bind(node.target.id, ("expr", node.value))
            else:
                bind_targets(node.target)
        elif isinstance(node, (ast.AugAssign, ast.For, ast.AsyncFor, ast.comprehension)):
            bind_targets(node.target)
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            bind_targets(node.optional_vars)
        elif isinstance(node, ast.NamedExpr):
            bind_targets(node.target)
        elif isinstance(node, ast.Delete):
            for target in node.targets:
                bind_targets(target)
        elif isinstance(node, ast.ExceptHandler):
            if node.name:
                bind(node.name, _OTHER)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bind(node.name, _OTHER)
        elif isinstance(node, ast.arg):
            bind(node.arg, _OTHER)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            for name in node.names:
                bind(name, _OTHER)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)):
            if node.name:
                bind(node.name, _OTHER)
        elif isinstance(node, ast.MatchMapping):
            if node.rest:
                bind(node.rest, _OTHER)
        elif isinstance(node, ast.TypeAlias):
            bind_targets(node.name)
        elif isinstance(node, (ast.TypeVar, ast.ParamSpec, ast.TypeVarTuple)):
            bind(node.name, _OTHER)
    return found


class _Deferred(Exception):
    """A dynamic import whose shape is not fully literal: the check says nothing about it."""


def private_package_access(source: str) -> list[str]:
    """Each place where `source` certainly reaches a private name of another package module, or imports a package
    module the Interface does not declare.

    Certain names. A name is a certain alias of a package module, of `importlib`, of `builtins`, of `import_module`,
    or of a builtin (`__import__`, `getattr`, `hasattr`, `setattr`, `delattr`, `vars`) only if every binding of it
    anywhere in the file, in any scope, binds that same thing. Bindings are: `import M as N`, `from pkg import mod as N`,
    `from builtins import X as N`, a simple assignment of a certain alias, of `builtins.X`, or of a fully qualified
    `activity_tracker_portal.mod`, and a fully literal `import_module` or `__import__` of the module. Every other
    Python binding form makes the name uncertain, and the check then says nothing about it. A builtin name the file
    never binds is the builtin. No scope or order is modelled.

    Refused: `N._x` on a certain package module or on `activity_tracker_portal.<mod>`; `getattr`, `hasattr`,
    `setattr`, or `delattr` of one with a literal private name; `vars(N)[...]`, `vars(N).get(...)`, `N.__dict__[...]`,
    and `N.__dict__.get(...)` with a literal private key; static imports of private names, of private package modules,
    or of package modules other than the three declared dependencies and this unit's own module; and fully literal
    `import_module` or `__import__` calls that do the same, including through a literal `fromlist`.

    A dynamic import is resolved only when the call has no `*` or `**` unpack and every argument that matters is a
    literal shape: `name` and `package` str constants, `globals` a dict display of literal keys and values with no
    `**`, `fromlist` a tuple, list, or set display of str constants, or None, `level` an int constant. Any other shape
    is deferred. Imports from this unit's own module are always permitted. Everything else, including uncertain names,
    non-literal arguments, star imports, and `exec` or `eval`, is left to review.
    """
    tree = ast.parse(source)
    bindings = _bindings(tree)
    found: list[str] = []

    def certain(name: str, seen: frozenset) -> tuple:
        if name in seen:
            return _UNCERTAIN
        values = bindings.get(name)
        if not values:
            if name in _BUILTIN_NAMES:
                return _builtin(name)
            if name == PACKAGE:
                return ("module", PACKAGE)
            return _UNCERTAIN
        results = set()
        for value in values:
            results.add(resolve(value[1], seen | {name}) if value[0] == "expr" else value)
        if len(results) == 1:
            result = results.pop()
            return _UNCERTAIN if result == _OTHER else result
        return _UNCERTAIN

    def resolve(expr: ast.AST, seen: frozenset = frozenset()) -> tuple:
        if isinstance(expr, ast.Name):
            return certain(expr.id, seen)
        if isinstance(expr, ast.Attribute):
            base = resolve(expr.value, seen)
            if base == ("module", PACKAGE) and not expr.attr.startswith("__"):
                return ("module", PACKAGE + "." + expr.attr)
            if base == _IMPORTLIB and expr.attr == "import_module":
                return _IMPORT_MODULE
            if base == _BUILTINS and expr.attr in _BUILTIN_NAMES:
                return _builtin(expr.attr)
            return _UNCERTAIN
        if isinstance(expr, ast.Call):
            try:
                imported = dynamic_import(expr, seen)
            except _Deferred:
                return _UNCERTAIN
            if imported is not None and _project(imported[1]):
                return ("module", imported[1])
        return _UNCERTAIN

    def string(expr: ast.AST | None) -> str:
        if isinstance(expr, ast.Constant) and type(expr.value) is str:
            return expr.value
        raise _Deferred

    def argument(call: ast.Call, position: int, keyword: str) -> ast.AST | None:
        if len(call.args) > position:
            return call.args[position]
        for item in call.keywords:
            if item.arg == keyword:
                return item.value
        return None

    def names_list(expr: ast.AST | None) -> tuple[str, ...]:
        if expr is None or (isinstance(expr, ast.Constant) and expr.value is None):
            return ()
        if isinstance(expr, (ast.Tuple, ast.List, ast.Set)):
            return tuple(string(item) for item in expr.elts)
        raise _Deferred

    def anchor(expr: ast.AST | None) -> str:
        if not isinstance(expr, ast.Dict) or any(key is None for key in expr.keys):
            raise _Deferred
        values = {}
        for key, value in zip(expr.keys, expr.values, strict=True):
            if not isinstance(key, ast.Constant) or not isinstance(value, ast.Constant):
                raise _Deferred
            values[key.value] = value.value
        package = values.get("__package__")
        if type(package) is not str:
            raise _Deferred
        return package

    def dynamic_import(call: ast.Call, seen: frozenset = frozenset()):
        """None if `call` is no import call; else (the module it loads, the module it returns, the fromlist names).
        A call whose shape is not fully literal raises _Deferred."""
        kind = resolve(call.func, seen)
        if kind not in (_IMPORT_MODULE, _builtin("__import__")):
            return None
        if any(isinstance(item, ast.Starred) for item in call.args) or any(
            k.arg is None for k in call.keywords
        ):
            raise _Deferred
        name = string(argument(call, 0, "name"))
        if kind == _IMPORT_MODULE:
            if name.startswith("."):
                resolved = _resolve_relative(name, string(argument(call, 1, "package")))
                if resolved is None:
                    raise _Deferred
                name = resolved
            return name, name, ()
        level_expr = argument(call, 4, "level")
        level = (
            0
            if level_expr is None
            else level_expr.value
            if isinstance(level_expr, ast.Constant)
            else None
        )
        if type(level) is not int or level < 0:
            raise _Deferred
        fromlist = names_list(argument(call, 3, "fromlist"))
        if level > 0:
            base = _resolve_relative("." * level, anchor(argument(call, 1, "globals")))
            if base is None:
                raise _Deferred
            loaded = base + ("." + name if name else "")
            returned = loaded if fromlist else base + ("." + name.split(".")[0] if name else "")
        else:
            loaded = name
            returned = loaded if fromlist else name.split(".")[0]
        return loaded, returned, fromlist

    def module_of(expr: ast.AST) -> str | None:
        result = resolve(expr)
        return result[1] if result[0] == "module" and result[1] != UNIT_MODULE else None

    def private_constant(expr: ast.AST) -> bool:
        return (
            isinstance(expr, ast.Constant)
            and type(expr.value) is str
            and expr.value.startswith("_")
        )

    def builtin_call(expr: ast.AST, names: tuple[str, ...]) -> bool:
        if not isinstance(expr, ast.Call):
            return False
        kind = resolve(expr.func)
        return kind[0] == "builtin" and kind[1] in names

    def dict_of_module(expr: ast.AST) -> bool:
        """`vars(N)` or `N.__dict__` for a certain package module N."""
        if isinstance(expr, ast.Attribute) and expr.attr == "__dict__":
            return module_of(expr.value) is not None
        return (
            builtin_call(expr, ("vars",))
            and len(cast(ast.Call, expr).args) == 1
            and module_of(cast(ast.Call, expr).args[0]) is not None
        )

    def check_import(line: int, loaded: str, names: tuple[str, ...]) -> None:
        """Refuse an import of `loaded`, and of `names` from it, that is private or not a declared module."""
        if not _project(loaded) or loaded == UNIT_MODULE:
            return
        if _private_path(loaded):
            found.append(f"line {line}: import of private module {loaded}")
        elif loaded != PACKAGE and loaded not in _ALLOWED_MODULES:
            found.append(f"line {line}: import of undeclared module {loaded}")
        for item in names:
            if item.startswith("_"):
                found.append(f"line {line}: import of private name {item} from {loaded}")
            elif loaded == PACKAGE and PACKAGE + "." + item not in _ALLOWED_MODULES:
                found.append(f"line {line}: import of undeclared module {PACKAGE}.{item}")

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                check_import(node.lineno, alias.name, ())
        elif isinstance(node, ast.ImportFrom):
            path = (
                (PACKAGE + ("." + node.module if node.module else ""))
                if node.level == 1
                else node.module
                if node.level == 0
                else None
            )
            if path is not None:
                check_import(
                    node.lineno,
                    path,
                    tuple(alias.name for alias in node.names if alias.name != "*"),
                )
        elif isinstance(node, ast.Attribute):
            if (
                node.attr.startswith("_")
                and not node.attr.startswith("__")
                and module_of(node.value) is not None
            ):
                found.append(f"line {node.lineno}: attribute {node.attr}")
        elif isinstance(node, ast.Subscript):
            if private_constant(node.slice) and dict_of_module(node.value):
                key = cast(ast.Constant, node.slice).value
                found.append(f"line {node.lineno}: namespace key {key}")
        elif isinstance(node, ast.Call):
            if (
                builtin_call(node, ("getattr", "hasattr", "setattr", "delattr"))
                and len(node.args) >= 2
                and module_of(node.args[0]) is not None
                and private_constant(node.args[1])
            ):
                found.append(
                    f"line {node.lineno}: {cast(ast.Constant, node.args[1]).value} by name"
                )
            func = node.func
            if (
                isinstance(func, ast.Attribute)
                and func.attr == "get"
                and node.args
                and private_constant(node.args[0])
                and dict_of_module(func.value)
            ):
                found.append(
                    f"line {node.lineno}: namespace key {cast(ast.Constant, node.args[0]).value}"
                )
            try:
                imported = dynamic_import(node)
            except _Deferred:
                imported = None
            if imported is not None:
                check_import(node.lineno, imported[0], imported[2])
    return found


class CallerFailure(BaseException):
    """A caller's exception that derives directly from BaseException."""


class NamedFailure(str):
    """A failure-name lookalike that also carries caller-owned data."""

    marker: str


class RaisingIterable:
    def __init__(self, failure_type, payload, stage):
        self.failure_type = failure_type
        self.payload = payload
        self.stage = stage

    def __iter__(self):
        if self.stage == "iter":
            self.raised = self.failure_type(self.payload)
            raise self.raised
        return self

    def __next__(self):
        self.raised = self.failure_type(self.payload)
        raise self.raised


class CountingIterable:
    """Iterable over `items` that counts how often it is iterated."""

    def __init__(self, items):
        self.items = list(items)
        self.opened = 0

    def __iter__(self):
        self.opened += 1
        return iter(self.items)


def allocated(cls: type):
    """An instance of `cls` from the first C-level `__new__` in its MRO, so that no Python-level allocator or
    constructor of the implementation runs."""
    for klass in cls.__mro__:
        new = vars(klass).get("__new__")
        if new is None or isinstance(new, (staticmethod, classmethod, types.FunctionType)):
            continue
        return new(cls)
    raise TypeError("no C-level allocator")


def forged_refusal(name, cls=None):
    """This module's private refusal, or a synthetic subclass of it, carrying `name`. It is allocated through the first
    C-level `__new__` in its own MRO, whatever public class it may also derive from, so none of the implementation's
    Python code runs; `args` is written and read back through the base descriptor, never the class's own `args`. If
    that cannot be done, the sub-case is skipped, visibly."""
    cls = module._Refusal if cls is None else cls
    try:
        refusal = allocated(cls)
        _BASE_ARGS.__set__(refusal, (name,))
        good = type(refusal) is cls and _BASE_ARGS.__get__(refusal) == (name,)
    except Exception as error:
        raise unittest.SkipTest(
            f"cannot forge {cls.__name__} without its constructor: {type(error).__name__}"
        ) from None
    if not good:
        raise unittest.SkipTest(f"cannot forge {cls.__name__} without its constructor")
    return refusal


def private_subclass(base: type, name: str, namespace: dict) -> type:
    """A synthetic subclass of this module's private refusal; skipped, visibly, if the class refuses subclassing."""
    try:
        return type(name, (base,), namespace)
    except Exception as error:
        raise unittest.SkipTest(
            f"cannot subclass {base.__name__}: {type(error).__name__}"
        ) from None


_ABSENT = object()


_CONTROL_EXCEPTIONS = (KeyboardInterrupt, SystemExit, GeneratorExit)


def range_refusal(
    args: Any = _ABSENT,
    failure: Any = _ABSENT,
    delete_failure: bool = False,
    cls: Any = RangeSummaryFailure,
):
    """A published RangeSummaryFailure, or a synthetic subclass, built only through its documented constructor with a
    documented failure name; no other object ever reaches a constructor. Other contents go in through the base `args`
    descriptor. Assigning or deleting `failure` is attempted directly, wherever the attribute lives; that step and its
    verification run under one guard, so any non-control exception from either skips the sub-case, visibly, and a
    deletion counts only if the attribute is then gone."""
    refusal = cls("range-input-invalid")
    if args is not _ABSENT:
        _BASE_ARGS.__set__(refusal, tuple(args))
    if failure is not _ABSENT:

        def assign() -> None:
            refusal.failure = failure

        _optional("the failure attribute cannot be assigned", assign)
    if delete_failure:

        def remove() -> None:
            del refusal.failure
            if hasattr(refusal, "failure"):
                raise LookupError("the failure attribute is still present after removal")

        _optional("the failure attribute cannot be removed", remove)
    return refusal


def _optional(reason: str, operation: Callable[[], None]) -> None:
    """Run an optional fixture step, its follow-up reads included, under one guard: process control propagates, and
    any other exception, a non-control exception group or a getter's KeyError included, skips the sub-case, visibly."""
    try:
        operation()
    except _CONTROL_EXCEPTIONS:
        raise
    except BaseException as error:
        raise unittest.SkipTest(f"{reason}: {type(error).__name__}") from None


HOOKS = ("__str__", "__repr__", "__getattribute__", "__eq__", "__hash__", "args", "__class__")


def recording_exception(base: type, hook: str, calls: list, armed: list, payload):
    """An exception of a subclass of `base` whose `hook` records its call while `armed[0]` is true, and otherwise
    behaves as the base's. Built before it is armed."""

    def note():
        if armed[0]:
            calls.append(hook)

    def get_attribute(self, name):
        note()
        return cast(Any, base).__getattribute__(self, name)

    def render(self):
        note()
        return getattr(base, hook)(self)

    def equal(self, other):
        note()
        return self is other

    def hashed(self):
        note()
        return id(self)

    members: dict[str, Any] = {
        "__getattribute__": get_attribute,
        "__str__": render,
        "__repr__": render,
        "__eq__": equal,
        "__hash__": hashed,
        "args": property(lambda self: (note(), _BASE_ARGS.__get__(self))[1]),
        "__class__": property(lambda self: (note(), type(self))[1]),
    }
    namespace: dict[str, Any] = {hook: members[hook]}
    if hook == "__eq__":
        namespace["__hash__"] = lambda self: id(self)
    # An `args` property goes on only after the exception is built, so a constructor that assigns `args` still works.
    late = {"args": namespace.pop("args")} if hook == "args" else {}
    if base is module._Refusal:
        kind = private_subclass(base, "Recording" + base.__name__, namespace)
        built = forged_refusal(payload, kind)
    else:
        kind = type("Recording" + base.__name__, (base,), namespace)
        built = (
            range_refusal(args=(payload,), cls=kind)
            if base is RangeSummaryFailure
            else kind(payload)
        )
    for name, member in late.items():
        try:
            setattr(kind, name, member)
        except Exception as error:
            raise unittest.SkipTest(
                f"cannot install {name} on {base.__name__}: {type(error).__name__}"
            ) from None
    return built


def hostile_value(base: type, value, hook: str, calls: list, raised: type):
    """A subclass instance of `base` equal to `value` whose `hook` records its call and raises."""

    def explode(*args, **kwargs):
        calls.append(hook)
        raise raised(MARKER_TEXT)

    kind = type("Hostile" + base.__name__.title(), (base,), {hook: explode})
    if base is date:
        return kind(value.year, value.month, value.day)
    if base is datetime:
        return kind(
            value.year,
            value.month,
            value.day,
            value.hour,
            value.minute,
            value.second,
            value.microsecond,
            tzinfo=value.tzinfo,
        )
    return kind(value)


def hostile_record(cls: type, calls: list):
    """An instance of a subclass of `cls` whose attribute reads record and raise, built without running `__init__`."""

    class CallerRecord(cls):  # ty: ignore[unsupported-base] - a synthetic subclass of whichever record class is given
        def __getattribute__(self, name):
            calls.append(name)
            raise ValueError(MARKER_TEXT)

    CallerRecord.__name__ = "Caller" + cls.__name__
    return object.__new__(CallerRecord)


# ---- Cross-process scenario (R2) ----


def scenario_inputs() -> list[tuple[str, dict]]:
    """Every call the cross-process tests make, built before any of them runs. Publication conditions are sets, so
    their order follows the hash seed. Every argument can be read more than once."""
    period = custom(D0, D0 + timedelta(days=14))
    d = dates_from(D0, 15)
    days = [
        derived("measured", d[0]).attached(frozenset({"superseded", "conflicted"})),
        built(
            DaySpec(
                d[1],
                "partial",
                frozenset({"source-conflict", "selection-unresolved"}),
                steps=812,
                first_id=21,
            )
        ).attached({"refresh-failed"}),
        derived("partial-crossing", d[2], (77, 5, 1)),
        derived("missing", d[3]),
        built(DaySpec(d[4], "failed", extra=("quarantined",), first_id=41)),
        derived("quarantined", d[5]).attached(["newer-evidence-pending", "newer-evidence-pending"]),
        built(DaySpec(d[6], "policy-pending", first_id=61)),
        derived("unresolved", d[8]),
        built(
            DaySpec(
                d[9],
                "measured",
                frozenset({"duplicate-grouped", "inferred-attribution"}),
                steps=SAFE,
                first_id=91,
            )
        ),
        decoded(
            built(
                DaySpec(
                    d[10], "measured", steps=12_345, first_id=101, processor="interpret-steps@2"
                )
            )
        ),
        derived("conflict", d[13]).attached(("reconciliation-pending",)),
    ]
    good = [given.day() for given in days]
    unsupported = built(
        DaySpec(d[14], "missing", derivation="derive-daily-steps@2", first_id=111)
    ).day()
    spaced = rebodied(
        built(DaySpec(d[14], "measured", steps=31, first_id=121)), b'{"steps": 31}'
    ).day()

    def call(days_, period_=period):
        return {"period": period_, "days": days_}

    return [
        ("compose", call(tuple(good))),
        ("compose", call(list(good[:5]))),
        ("generator", call(tuple(good[3:]))),
        ("compose", call(())),
        ("compose", call(tuple(good[8:9]), custom(d[9], d[9]))),
        ("compose", call(good[:11] + [unsupported])),
        ("compose", call(good[:11] + [spaced])),
        ("compose", call([good[1], good[0]])),
        ("compose", call(good, datetime(2026, 1, 10))),
        ("compose", call({good[0]: 1})),
        ("upstream-error", call(tuple(good))),
        ("upstream-refusal", call(tuple(good))),
    ]


def rendered(value):
    """A value's public fields as JSON-ready data, for comparison across processes."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            item.name: rendered(getattr(value, item.name)) for item in dataclasses.fields(value)
        }
    if isinstance(value, tuple):
        return [rendered(item) for item in value]
    if isinstance(value, date):
        return value.isoformat()
    return value


def scenario_text(calls=None) -> str:
    """Every scenario call's result, rendered as text for comparison across processes."""
    out = []
    for operation, given in scenario_inputs() if calls is None else calls:
        try:
            if operation == "compose":
                result = compose_steps_range(**given)
            elif operation == "generator":
                result = compose_steps_range(
                    period=given["period"], days=(day for day in given["days"])
                )
            elif operation == "upstream-error":
                with summarize_replaced(raising(lambda: ValueError(MARKER_TEXT))):
                    result = compose_steps_range(**given)
            else:
                with summarize_replaced(
                    raising(lambda: RangeSummaryFailure("range-input-invalid"))
                ):
                    result = compose_steps_range(**given)
            out.append(
                [
                    repr(result),
                    rendered(result.range_summary),
                    result.total_steps,
                    [
                        [
                            day.local_date.isoformat(),
                            day.primary_state,
                            list(day.evidence_conditions),
                            list(day.publication_conditions),
                            day.steps,
                        ]
                        for day in result.days
                    ],
                ]
            )
        except StepsRangeFailure as failure:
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


# ---- The walker (R14), reused unchanged from derive-daily-steps@1 and duplicate-observation-contract@1 ----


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


# Shared vocabulary that an implementation's own constants may be, so it is not counted as input.
VOCABULARY = frozenset(
    {
        DERIVE_V1,
        SUMMARY_V1,
        RANGE_V1,
        V1,
        PV,
        "daily-steps",
        "steps",
        "none",
        "custom",
        *STATE_NAMES,
        *EVIDENCE_NAMES,
        *PUBLICATION_NAMES,
        *FAILURES,
        *range_summary_contract.FAILURES,
        *range_summary_contract.PERIOD_KINDS,
    }
)
OPENED = (
    RangePeriod,
    RangeDay,
    HealthSummary,
    SummaryHeader,
    Coverage,
    DataWatermark,
    DeliveryPosition,
    Given,
    Facts,
)


def input_objects(*values) -> set[int]:
    """Identities of the given values, their elements, and their non-trivial field values, at any depth. Only exact
    types are opened, so no caller hook runs; shared singletons and vocabulary are not counted."""
    objects = []

    def add(value, depth: int = 0) -> None:
        kind = type(value)
        if value is None or kind is bool or depth > 10:
            return
        if kind is int:
            if abs(value) > 256:
                objects.append(value)
            return
        if kind is str:
            if len(value) > 1 and value not in VOCABULARY:
                objects.append(value)
            return
        if kind in (bytes, tuple, frozenset) and len(value) <= (1 if kind is bytes else 0):
            return
        objects.append(value)
        if kind in OPENED:
            for item in dataclasses.fields(kind):
                add(getattr(value, item.name), depth + 1)
        elif kind is dict:
            for key, item in value.items():
                add(key, depth + 1)
                add(item, depth + 1)
        elif kind in (list, tuple, set, frozenset):
            for item in value:
                add(item, depth + 1)
        elif kind in (RaisingIterable, CountingIterable, types.SimpleNamespace):
            for item in vars(value).values():
                add(item, depth + 1)

    for value in values:
        add(value)
    return {id(item) for item in objects}


def marker_free(text: str) -> bool:
    return not any(marker in text for marker in MARKER_TEXTS)


# ---- Checks ----


class Checks(unittest.TestCase):
    maxDiff = None

    def check_result(self, result, period: RangePeriod, givens) -> None:
        """Compare every field with the model, including value types."""
        self.assertIs(type(result), StepsRange)
        self.assertEqual([f.name for f in dataclasses.fields(result)], RANGE_FIELDS)
        self.assertIs(type(result.composition_version), str)
        self.assertEqual(result.composition_version, V1)
        self.assertIs(type(result.range_summary), RangeSummary)
        self.assertEqual(result.range_summary, expected_range_summary(period, givens))
        self.assertIs(type(result.days), tuple)
        for day in result.days:
            self.assertIs(type(day), StepsDay)
            self.assertIs(type(day.local_date), date)
            self.assertIs(type(day.primary_state), str)
            self.assertIs(type(day.evidence_conditions), tuple)
            self.assertIs(type(day.publication_conditions), tuple)
            for name in day.evidence_conditions + day.publication_conditions:
                self.assertIs(type(name), str)
            self.assertTrue(day.steps is None or type(day.steps) is int)
        got = [
            (
                d.local_date,
                d.primary_state,
                d.evidence_conditions,
                d.publication_conditions,
                d.steps,
            )
            for d in result.days
        ]
        self.assertEqual(got, expected_days(givens))
        total = expected_total(givens)
        self.assertEqual(result.total_steps, total)
        self.assertIs(type(result.total_steps), type(total))

    def composed(self, period: RangePeriod, givens, days=None) -> StepsRange:
        """Compose the fixtures' days and compare the result with the model."""
        givens = list(givens)
        result = compose_steps_range(
            period=period, days=[g.day() for g in givens] if days is None else days
        )
        self.check_result(result, period, givens)
        return result

    def refused(self, expected: str, period, days) -> StepsRangeFailure:
        with self.assertRaises(StepsRangeFailure) as caught:
            compose_steps_range(period=period, days=days)
        failure = caught.exception
        self.assertIs(type(failure), StepsRangeFailure)
        self.assertEqual(failure.args, (expected,))
        self.assertIs(failure.failure, FAILURES[FAILURES.index(expected)])
        self.assertIsNone(failure.__cause__)
        self.assertIsNone(failure.__context__)
        return failure

    def refused_before_range_checks(self, expected: str, period, days) -> None:
        """Refused, and range_summary_contract.summarize_range was never called."""
        with summarize_replaced() as calls:
            self.refused(expected, period, days)
        self.assertEqual(calls, [], "summarize_range was called")

    def captured(self, period, days, behaviour=None) -> StepsRangeFailure:
        # assertRaises clears the traceback, so the failure is caught by hand while its traceback is attached.
        outcome = None
        try:
            if behaviour is None:
                compose_steps_range(period=period, days=days)
            else:
                with summarize_replaced(behaviour):
                    compose_steps_range(period=period, days=days)
        except StepsRangeFailure as failure:
            outcome = failure
        if hasattr(behaviour, "prepared"):
            self.assertTrue(behaviour.raised, "the stand-in did not raise")
            self.assertTrue(all(item is behaviour.prepared for item in behaviour.raised))
        if outcome is None:
            self.fail("no StepsRangeFailure was raised")
        return outcome

    def check_failure(
        self,
        failure: StepsRangeFailure,
        expected: str,
        forbidden: set[int],
        hook_calls: list | None = None,
    ) -> None:
        """R14 on one failure: its type, name, arguments, attributes, chaining, text, and traceback."""
        if hook_calls is not None:
            self.assertEqual(hook_calls, [], "a caller hook ran")
        self.assertIs(type(failure), StepsRangeFailure)
        name = FAILURES[FAILURES.index(expected)]
        self.assertEqual(failure.args, (expected,))
        self.assertIs(failure.args[0], name)
        self.assertIs(failure.failure, name)
        self.assertEqual(vars(failure), {"failure": name})
        self.assertIsNone(failure.__cause__)
        self.assertIsNone(failure.__context__)
        self.assertFalse(held(failure.args, forbidden, set()), "failure args")
        self.assertFalse(held(vars(failure), forbidden, set()), "failure attributes")
        for text in (
            str(failure),
            repr(failure),
            repr(failure.args),
            repr(vars(failure)),
            "".join(traceback.format_exception(failure)),
        ):
            self.assertTrue(marker_free(text), text[-2000:])
        # The caller's own frames, in this file, hold its input; every frame after them belongs to the call.
        here = os.path.realpath(__file__)
        first = failure.__traceback__
        while first is not None and os.path.realpath(first.tb_frame.f_code.co_filename) == here:
            first = first.tb_next
        self.assertIsNotNone(first, "the failure was not raised by the unit")
        tb = first
        while tb is not None:
            for local, value in tb.tb_frame.f_locals.items():
                self.assertFalse(
                    held(value, forbidden, set()),
                    f"local {local!r} of {tb.tb_frame.f_code.co_name}",
                )
            tb = tb.tb_next
        rendered = "".join(
            traceback.TracebackException(
                type(failure), failure, first, capture_locals=True
            ).format()
        )
        self.assertTrue(marker_free(rendered), rendered[-2000:])

    def assert_safe_failure(
        self,
        expected: str,
        period,
        days,
        *,
        behaviour=None,
        payloads=(),
        hook_calls: list | None = None,
    ) -> StepsRangeFailure:
        forbidden = input_objects(period, days, *payloads) | {
            id(p) for p in payloads if type(p) is not str or p not in VOCABULARY
        }
        failure = self.captured(period, days, behaviour)
        self.check_failure(failure, expected, forbidden, hook_calls)
        return failure

    def in_contexts(self, check) -> None:
        """Run `check` in five contexts: a plain call; while the caller handles a `ValueError` carrying markers; while it
        handles a `JSONDecodeError` whose document carries a marker; inside a generator's `throw`; and inside a context
        manager's `__exit__`."""
        check()
        try:
            raise ValueError(MARKER_TEXT, MARKER_DATE, MARKER_STEPS)
        except ValueError:
            check()
        try:
            json.loads('{"steps": "' + MARKER_TEXT + '",}')
        except json.JSONDecodeError:
            check()

        def suspended():
            try:
                yield
            except ValueError:
                check()

        generator = suspended()
        next(generator)
        with self.assertRaises(StopIteration):
            generator.throw(ValueError(MARKER_TEXT))

        class ExitCheck:
            def __enter__(self):
                return self

            def __exit__(self, *exception):
                check()
                return True

        with ExitCheck():
            raise ValueError(MARKER_TEXT)

    def own_code_probe(self, factory, control: bool = False) -> None:
        """An unexpected exception in the unit's own phase-2 code (R13), without fixing its internal layout: while the
        unit composes a valid range, `hashlib.sha256`, which R7 names, raises `factory()` for calls made directly from
        the unit's module, and works normally for every other caller. Summaries are built first, and `summarize_range`
        runs for real with the real digest. If the fault ran, a control exception propagates as the very object raised,
        and anything else is steps-range-invariant-violated with R14's hygiene; a normal result fails. A unit that bound
        the digest at import, so the fault never ran, must compose normally."""
        period, givens = base_range()
        days = [g.day() for g in givens]
        forbidden = input_objects(period, days)
        raised = []
        real_sha256 = hashlib.sha256

        def failing(*args, **kwargs):
            # Only a call made directly by the unit's own code is injected; every other caller, including a
            # dependency, gets the real digest.
            if sys._getframe(1).f_globals.get("__name__") != module.__name__:
                return real_sha256(*args, **kwargs)
            raised.append(factory())
            raise raised[-1]

        def unpatched(real, kwargs):
            with mock.patch.object(hashlib, "sha256", real_sha256):
                return real(**kwargs)

        with summarize_replaced(unpatched), mock.patch.object(hashlib, "sha256", failing):
            try:
                outcome = compose_steps_range(period=period, days=days)
            except StepsRangeFailure as failure:
                outcome = failure
            except (KeyboardInterrupt, SystemExit, GeneratorExit) as stopped:
                if not control:
                    raise
                outcome = stopped
        if not raised:
            self.check_result(outcome, period, givens)
        elif type(outcome) is StepsRange:
            self.fail("the injected digest fault ran, but the unit returned a result")
        elif control:
            self.assertIs(outcome, raised[-1])
        else:
            self.check_failure(
                cast(StepsRangeFailure, outcome),
                INVARIANT,
                forbidden | {id(item) for item in raised},
            )


def base_range() -> tuple[RangePeriod, list[Given]]:
    """A small valid range: a measured day with a publication condition, a missing day, and an absent date."""
    period = custom(D0, D0 + timedelta(days=2))
    return period, [
        built(
            DaySpec(
                D0,
                "measured",
                frozenset({"duplicate-grouped"}),
                ("conflicted",),
                steps=4321,
                first_id=11,
            )
        ),
        built(DaySpec(D0 + timedelta(days=1), "missing")),
    ]


def with_day(givens: list[Given], index: int, given: Given) -> list[Given]:
    out = list(givens)
    out[index] = given
    return out


# ---- R1 ----


class R1GovernedScopeContract(unittest.TestCase):
    def test_contract_shape_and_dependencies(self) -> None:
        self.assertEqual(
            (CONTRACT["contract_schema"], CONTRACT["scope"], CONTRACT["version"], CONTRACT["kind"]),
            (1, "compose-steps-range", "1", "leaf"),
        )
        self.assertEqual(
            CONTRACT["dependencies"],
            [
                {"scope": "range-summary-contract", "version": "1"},
                {"scope": "derive-daily-steps", "version": "1"},
                {"scope": "summary-contract", "version": "1"},
            ],
        )
        self.assertEqual(
            [(item["name"], item["outcome"]) for item in CONTRACT["named_failures"]],
            [
                ("steps-range-input-invalid", "invariant-refusal"),
                ("steps-range-derivation-unsupported", "refusal"),
                ("steps-range-invariant-violated", "invariant-refusal"),
            ],
        )
        self.assertEqual(
            [item["name"] for item in CONTRACT["inputs"]],
            ["range_period", "daily_steps_summaries", "publication_conditions"],
        )
        self.assertEqual({item["mode"] for item in CONTRACT["inputs"]}, {"pure"})
        self.assertEqual(CONTRACT["observable_effects"], [])
        oracle = CONTRACT["acceptance_oracle"]
        self.assertEqual(oracle["specification"], "packs/compose-steps-range-1.spec.md")
        self.assertEqual(
            oracle["executable_tests"], {"python": "tests/acceptance/test_compose_steps_range_1.py"}
        )
        self.assertEqual(oracle["runner"], "tests/acceptance/run_compose_steps_range_1.sh")
        self.assertEqual(oracle["languages"], ["python"])

    def test_effects_declaration_is_empty(self) -> None:
        self.assertEqual(EFFECTS, {"effects_format": 1, "effects": []})

    def test_scope_map_row_does_not_contradict_contract(self) -> None:
        row = next(
            line for line in SCOPE_MAP.splitlines() if line.startswith("| `compose-steps-range` |")
        )
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        self.assertEqual(cells[1], "leaf")
        self.assertEqual(
            set(re.findall(r"`([a-z0-9-]+)`", cells[-1])),
            {item["scope"] for item in CONTRACT["dependencies"]},
        )
        # Decisions 4, 5, 7, 8, and ADR 0041.
        for phrase in (
            "safe known",
            "measured and partial",
            "no total when no date has a value",
            "one entry per given day",
            "unchanged range-summary-contract result",
            "complete flag",
            "no mean, projection, or rounding",
        ):
            self.assertIn(phrase, cells[4])


# ---- R2 ----


class R2PureAndDeterministic(Checks):
    def test_same_input_gives_equal_results(self) -> None:
        calls = scenario_inputs()
        period, givens = (
            custom(D0, D0 + timedelta(days=29)),
            random_givens(random.Random(7), dates_from(D0, 30)),
        )
        first = self.composed(period, givens)
        days = [g.day() for g in givens]
        rebuilt = [
            RangeDay(dataclasses.replace(day.summary), list(day.publication_conditions) * 2)
            for day in days
        ]
        variants = [
            tuple(days),
            iter(days),
            (day for day in days),
            rebuilt,
            [RangeDay(day.summary, frozenset(day.publication_conditions)) for day in days],
            [RangeDay(day.summary, set(day.publication_conditions)) for day in days],
            [decoded(g).day() for g in givens],
        ]
        for index, variant in enumerate(variants):
            with self.subTest(variant=index):
                again = compose_steps_range(period=period, days=variant)
                self.assertEqual(again, first)
                self.assertEqual(repr(again), repr(first))
        self.assertEqual(scenario_text(calls), scenario_text(calls))
        self.assertEqual(scenario_text(calls), scenario_text(scenario_inputs()))

    def test_result_ignores_host_timezone_locale_and_hash_seed(self) -> None:
        expected = scenario_text()
        code = "import test_compose_steps_range_1 as t; print(t.scenario_text())"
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

    def test_compose_reads_no_clock_or_io(self) -> None:
        text = scenario_text()
        # The scenario gives results and refusals with every failure name.
        for name in FAILURES:
            self.assertIn(json.dumps([name]), text)
        code = r"""
import json, os, sys, time, logging, zoneinfo
# Modules an implementation commonly needs are imported first, and the published modules this unit uses.
import hashlib, re, decimal, fractions, dataclasses, typing, collections, functools, itertools, math, unicodedata
import copy, enum, struct, base64, datetime, string, operator, bisect, heapq, io, traceback, types, inspect
import contextlib, pathlib, sqlite3, shutil, importlib.resources, collections.abc, numbers, codecs, unittest
import locale, calendar, _strptime, json.decoder, json.encoder, binascii, textwrap, weakref, array, ipaddress
import random, signal, subprocess, statistics, unittest.mock
import activity_tracker_portal.summary_contract, activity_tracker_portal.range_summary_contract
import activity_tracker_portal.derive_daily_steps, activity_tracker_portal.interpret_steps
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
        # A module's own top-level code may read the environment while it is being imported.
        if phase[0] == "calls" and not loading():
            self.reads.append(str(key)[:40])
    def copy(self):
        self.note("*"); return dict(self.inner)
    def keys(self):
        self.note("*"); return self.inner.keys()
    def values(self):
        self.note("*"); return self.inner.values()
    def items(self):
        self.note("*"); return self.inner.items()
    def __eq__(self, other):
        self.note("*"); return self.inner == other
    __hash__ = None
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
# os.getenvb are covered too. They are guarded before the unit is imported, so a name it binds at import, such as
# `from os import environb`, is the guarded mapping.
original = os.environ
os.environ = Environ(original)
original_bytes = os.environb if os.supports_bytes_environ else None
if original_bytes is not None:
    os.environb = Environ(original_bytes)
import activity_tracker_portal.compose_steps_range as module
import test_compose_steps_range_1 as t
# Every input is built, through the published processor and derivation, before the calls begin.
calls = t.scenario_inputs()
phase[0] = "calls"
try:
    first = t.scenario_text(calls)
    second = t.scenario_text(calls)
finally:
    phase[0] = "done"
    os.environ = original
    if original_bytes is not None:
        os.environb = original_bytes
print(json.dumps({"events": events, "clock": clocks, "environment": environment_reads, "logs": records,
                  "same": first == second, "expected": first == t.scenario_text(calls)}))
"""
        stdout, stderr = run_python(code, {"TZ": "Europe/London"})
        self.assertEqual(stderr, "")
        self.assertEqual(len(stdout.strip().splitlines()), 1, stdout)
        self.assertEqual(
            json.loads(stdout),
            {
                "events": [],
                "clock": [],
                "environment": [],
                "logs": [],
                "same": True,
                "expected": True,
            },
        )

    def test_input_is_not_mutated(self) -> None:
        period, givens = (
            custom(D0, D0 + timedelta(days=39)),
            random_givens(random.Random(31), dates_from(D0, 40)),
        )
        conditions = [
            ["superseded", "conflicted", "superseded"],
            ("refresh-failed",),
            {"conflicted"},
            frozenset({"reconciliation-pending"}),
        ]
        givens = [g.attached(conditions[k % 4]) if k % 3 == 0 else g for k, g in enumerate(givens)]
        days = [g.day() for g in givens]
        given_days = list(days)

        def snapshot():
            return (
                [id(day) for day in given_days],
                [id(day.publication_conditions) for day in given_days],
                [repr(sorted(day.publication_conditions)) for day in given_days],
                [
                    list(day.publication_conditions)
                    for day in given_days
                    if type(day.publication_conditions) is list
                ],
                [(id(day.summary), day.summary) for day in given_days],
            )

        before = snapshot()
        result = compose_steps_range(period=period, days=given_days)
        self.check_result(result, period, givens)
        self.assertEqual(snapshot(), before)
        self.assertEqual(given_days, days)
        self.assertEqual(period, custom(D0, D0 + timedelta(days=39)))

    def test_values_are_frozen(self) -> None:
        day = StepsDay(D0, "measured", ("duplicate-grouped",), ("conflicted",), 4321)
        summary = range_summary_contract.summarize_range(
            measure="daily-steps",
            record_type="steps",
            period=custom(D0, D0),
            days=[built(DaySpec(D0)).day()],
        )
        value = StepsRange(V1, summary, (day,), 4321)
        for item, names in ((day, DAY_FIELDS), (value, RANGE_FIELDS)):
            with self.subTest(type(item).__name__):
                self.assertTrue(dataclasses.is_dataclass(item))
                self.assertTrue(type(item).__dataclass_params__.frozen)
                self.assertEqual([f.name for f in dataclasses.fields(item)], names)
                for name in names:
                    with self.assertRaises(dataclasses.FrozenInstanceError):
                        setattr(item, name, None)
                self.assertEqual(dataclasses.replace(item), item)
                self.assertEqual(hash(dataclasses.replace(item)), hash(item))
        self.assertTrue(issubclass(StepsRangeFailure, Exception))
        self.assertFalse(issubclass(StepsRangeFailure, RangeSummaryFailure))
        for name in FAILURES:
            failure = StepsRangeFailure(name)
            self.assertEqual(failure.args, (name,))
            self.assertIs(failure.failure, name)
            self.assertEqual(vars(failure), {"failure": name})


# ---- R3 ----


class R3Constants(unittest.TestCase):
    def test_constants_are_exact(self) -> None:
        self.assertEqual(COMPOSITION_VERSION, "compose-steps-range@1")
        self.assertEqual((MEASURE, RECORD_TYPE), ("daily-steps", "steps"))
        self.assertEqual(SUPPORTED_DERIVATION_VERSIONS, ("derive-daily-steps@1",))
        self.assertIs(type(SUPPORTED_DERIVATION_VERSIONS), tuple)
        self.assertEqual(DAILY_STEPS_MAX, 9_007_199_254_740_991)
        self.assertIs(type(DAILY_STEPS_MAX), int)
        self.assertEqual(
            FAILURES,
            (
                "steps-range-input-invalid",
                "steps-range-derivation-unsupported",
                "steps-range-invariant-violated",
            ),
        )
        self.assertIs(type(FAILURES), tuple)
        for value in (
            COMPOSITION_VERSION,
            MEASURE,
            RECORD_TYPE,
            *SUPPORTED_DERIVATION_VERSIONS,
            *FAILURES,
        ):
            self.assertIs(type(value), str)

    def test_shared_names_are_the_dependencies_objects(self) -> None:
        self.assertIs(MEASURE, derive_daily_steps.MEASURE)
        self.assertIs(RECORD_TYPE, derive_daily_steps.RECORD_TYPE)
        self.assertEqual(len(SUPPORTED_DERIVATION_VERSIONS), 1)
        self.assertIs(SUPPORTED_DERIVATION_VERSIONS[0], derive_daily_steps.DERIVATION_VERSION)
        self.assertIn(RECORD_TYPE, summary_contract.MEASURES[MEASURE])
        self.assertEqual(DAILY_STEPS_MAX, 2**53 - 1)
        # No state, condition, or period name of its own: any other public tuple of names is a dependency's object.
        shared = [
            summary_contract.PRIMARY_STATES,
            summary_contract.NO_VALUE_PRECEDENCE,
            summary_contract.STANDINGS,
            summary_contract.REPORTED_CONDITIONS,
            summary_contract.COMPUTED_CONDITIONS,
            summary_contract.EVIDENCE_CONDITIONS,
            summary_contract.PUBLICATION_CONDITIONS,
            summary_contract.FAILURES,
            range_summary_contract.PERIOD_KINDS,
            range_summary_contract.FAILURES,
        ]
        for name, value in vars(module).items():
            if name.startswith("_") or name in ("FAILURES", "SUPPORTED_DERIVATION_VERSIONS"):
                continue
            if type(value) in (tuple, frozenset) and all(type(item) is str for item in value):
                self.assertTrue(any(value is item for item in shared), name)


# ---- R4 ----


def type_fault_cases() -> list[tuple[str, Any, Any]]:
    """Each phase-1 type fault in an otherwise valid range: (label, period, days)."""
    period, givens = base_range()
    measured = givens[0]
    summary, header = measured.summary, measured.summary.header
    position = header.watermark.positions[0]

    class Text(str):
        pass

    class Number(int):
        pass

    class Day(date):
        pass

    class Moment(datetime):
        pass

    class Names(tuple):
        pass

    class Data(bytes):
        pass

    class CallerZone(tzinfo):
        def utcoffset(self, value):
            return timedelta(0)

    def days(given=measured, conditions=None):
        first = RangeDay(given.summary, ["conflicted"] if conditions is None else conditions)
        return [first, givens[1].day()]

    def header_case(**changes):
        return days(with_header(measured, **changes))

    def summary_case(**changes):
        return days(with_summary(measured, **changes))

    def watermark_case(**changes):
        return header_case(watermark=dataclasses.replace(header.watermark, **changes))

    def position_case(**changes):
        return watermark_case(positions=(dataclasses.replace(position, **changes),))

    with resource_files("tzdata.zoneinfo").joinpath("UTC").open("rb") as stream:
        zone = ZoneInfo.from_file(stream, key="UTC")
    cases = [
        ("period is a tuple", (period.kind, period.first_date, period.last_date), days()),
        (
            "period is a namespace",
            types.SimpleNamespace(kind="custom", first_date=D0, last_date=period.last_date),
            days(),
        ),
        ("period is None", None, days()),
        (
            "period subclass",
            type("CallerPeriod", (RangePeriod,), {})("custom", D0, period.last_date),
            days(),
        ),
        ("period kind bytes", cast(Any, RangePeriod)(b"custom", D0, period.last_date), days()),
        ("period kind str subclass", RangePeriod(Text("custom"), D0, period.last_date), days()),
        (
            "period first datetime",
            RangePeriod("custom", datetime(2026, 1, 10), period.last_date),
            days(),
        ),
        ("period last datetime", RangePeriod("custom", D0, datetime(2026, 1, 12)), days()),
        (
            "period first text",
            cast(Any, RangePeriod)("custom", "2026-01-10", period.last_date),
            days(),
        ),
        ("period last date subclass", RangePeriod("custom", D0, Day(2026, 1, 12)), days()),
        (
            "period first ordinal",
            cast(Any, RangePeriod)("custom", D0.toordinal(), period.last_date),
            days(),
        ),
        ("day is a tuple", period, [(measured.summary, ["conflicted"])]),
        ("day is a summary", period, [measured.summary]),
        (
            "day is a namespace",
            period,
            [types.SimpleNamespace(summary=measured.summary, publication_conditions=())],
        ),
        ("day subclass", period, [type("CallerDay", (RangeDay,), {})(measured.summary, ())]),
        ("conditions generator", period, days(conditions=(name for name in ["conflicted"]))),
        ("conditions iterator", period, days(conditions=iter(["conflicted"]))),
        ("conditions str", period, days(conditions="conflicted")),
        ("conditions None", period, [cast(Any, RangeDay)(measured.summary, None), givens[1].day()]),
        ("conditions dict", period, days(conditions={"conflicted": 1})),
        ("conditions keys view", period, days(conditions={"conflicted": 1}.keys())),
        ("conditions deque", period, days(conditions=collections.deque(["conflicted"]))),
        (
            "conditions list subclass",
            period,
            days(conditions=type("Names", (list,), {})(["conflicted"])),
        ),
        ("conditions tuple subclass", period, days(conditions=Names(("conflicted",)))),
        (
            "conditions set subclass",
            period,
            days(conditions=type("Names", (set,), {})({"conflicted"})),
        ),
        (
            "conditions frozenset subclass",
            period,
            days(conditions=type("Names", (frozenset,), {})({"conflicted"})),
        ),
        ("condition bytes", period, days(conditions=[b"conflicted"])),
        ("condition str subclass", period, days(conditions=[Text("conflicted")])),
        ("condition None", period, days(conditions=("conflicted", None))),
        (
            "summary subclass",
            period,
            days(
                dataclasses.replace(
                    measured,
                    summary=type("CallerSummary", (HealthSummary,), {})(
                        *(getattr(summary, f.name) for f in dataclasses.fields(summary))
                    ),
                )
            ),
        ),
        (
            "header subclass",
            period,
            summary_case(
                header=type("CallerHeader", (SummaryHeader,), {})(
                    *(getattr(header, f.name) for f in dataclasses.fields(header))
                )
            ),
        ),
        (
            "header bytes bytearray",
            period,
            summary_case(header_bytes=bytearray(summary.header_bytes)),
        ),
        (
            "header bytes memoryview",
            period,
            summary_case(header_bytes=memoryview(summary.header_bytes)),
        ),
        ("header bytes text", period, summary_case(header_bytes=summary.header_bytes.decode())),
        ("evidence bytes None", period, summary_case(evidence_bytes=None)),
        (
            "evidence bytes subclass",
            period,
            summary_case(evidence_bytes=Data(summary.evidence_bytes)),
        ),
        (
            "body bytearray",
            period,
            summary_case(body_bytes=bytearray(cast(bytes, summary.body_bytes))),
        ),
        ("body text", period, summary_case(body_bytes=cast(bytes, summary.body_bytes).decode())),
        (
            "body memoryview",
            period,
            summary_case(body_bytes=memoryview(cast(bytes, summary.body_bytes))),
        ),
        (
            "summary digest bytes",
            period,
            summary_case(summary_sha256=summary.summary_sha256.encode()),
        ),
        ("summary digest None", period, summary_case(summary_sha256=None)),
    ]
    for name in (
        "contract_version",
        "derivation_version",
        "measure",
        "record_type",
        "processor_version",
        "primary_state",
    ):
        value = getattr(header, name)
        cases += [
            (f"{name} bytes", period, header_case(**{name: value.encode()})),
            (f"{name} None", period, header_case(**{name: None})),
            (f"{name} str subclass", period, header_case(**{name: Text(value)})),
        ]
    cases += [
        ("local date datetime", period, header_case(local_date=datetime(2026, 1, 10))),
        ("local date text", period, header_case(local_date="2026-01-10")),
        ("local date subclass", period, header_case(local_date=Day(2026, 1, 10))),
        ("selection policy bool", period, header_case(source_selection_policy=True)),
        ("selection policy float", period, header_case(source_selection_policy=7.0)),
        ("selection policy text", period, header_case(source_selection_policy="7")),
        ("selection policy subclass", period, header_case(source_selection_policy=Number(7))),
        ("fallback identities list", period, header_case(fallback_timezone_identities=[FALLBACK])),
        (
            "fallback identities subclass",
            period,
            header_case(fallback_timezone_identities=Names((FALLBACK,))),
        ),
        (
            "fallback identity bytes",
            period,
            header_case(fallback_timezone_identities=(FALLBACK.encode(),)),
        ),
        (
            "fallback identity subclass",
            period,
            header_case(fallback_timezone_identities=(Text(FALLBACK),)),
        ),
        ("fallback identities None", period, header_case(fallback_timezone_identities=None)),
        (
            "evidence conditions list",
            period,
            header_case(evidence_conditions=["duplicate-grouped"]),
        ),
        (
            "evidence conditions frozenset",
            period,
            header_case(evidence_conditions=frozenset({"duplicate-grouped"})),
        ),
        (
            "evidence conditions subclass",
            period,
            header_case(evidence_conditions=Names(("duplicate-grouped",))),
        ),
        (
            "evidence condition bytes",
            period,
            header_case(evidence_conditions=(b"duplicate-grouped",)),
        ),
        (
            "evidence condition subclass",
            period,
            header_case(evidence_conditions=(Text("duplicate-grouped"),)),
        ),
        ("coverage tuple", period, header_case(coverage=(2, 0, 0, 0, 0, 0))),
        (
            "coverage subclass",
            period,
            header_case(coverage=type("CallerCoverage", (Coverage,), {})(2, 0, 0, 0, 0, 0)),
        ),
        (
            "watermark tuple",
            period,
            header_case(
                watermark=(header.watermark.positions, header.watermark.evidence_set_sha256)
            ),
        ),
        (
            "watermark subclass",
            period,
            header_case(
                watermark=type("CallerWatermark", (DataWatermark,), {})(
                    header.watermark.positions, header.watermark.evidence_set_sha256
                )
            ),
        ),
        (
            "body digest bytes",
            period,
            header_case(body_sha256=cast(str, header.body_sha256).encode()),
        ),
        ("body digest subclass", period, header_case(body_sha256=Text(header.body_sha256))),
        ("positions list", period, watermark_case(positions=list(header.watermark.positions))),
        ("positions subclass", period, watermark_case(positions=Names(header.watermark.positions))),
        ("position tuple", period, watermark_case(positions=(dataclasses.astuple(position),))),
        (
            "position subclass",
            period,
            watermark_case(
                positions=(
                    type("CallerPosition", (DeliveryPosition,), {})(
                        *(getattr(position, f.name) for f in dataclasses.fields(position))
                    ),
                )
            ),
        ),
        ("evidence digest bytes", period, watermark_case(evidence_set_sha256=b"0" * 64)),
        ("evidence digest None", period, watermark_case(evidence_set_sha256=None)),
        ("installation bytes", period, position_case(installation_id=b"installation-a")),
        ("installation subclass", period, position_case(installation_id=Text("installation-a"))),
        ("sequence bool", period, position_case(sequence=True)),
        ("sequence float", period, position_case(sequence=41.0)),
        ("sequence text", period, position_case(sequence="41")),
        ("sequence subclass", period, position_case(sequence=Number(41))),
    ]
    for name in COVERAGE_FIELDS:
        counts = {field: getattr(header.coverage, field) for field in COVERAGE_FIELDS}
        for label, value in (
            ("bool", bool(counts[name])),
            ("float", float(counts[name])),
            ("text", str(counts[name])),
            ("subclass", Number(counts[name])),
            ("None", None),
        ):
            cases.append(
                (
                    f"coverage {name} {label}",
                    period,
                    header_case(coverage=cast(Any, Coverage)(**{**counts, name: value})),
                )
            )
    for name in ("receipt_time", "processed_at"):
        value = getattr(position, name)
        cases += [
            (f"{name} naive", period, position_case(**{name: value.replace(tzinfo=None)})),
            (f"{name} date", period, position_case(**{name: value.date()})),
            (f"{name} text", period, position_case(**{name: value.isoformat()})),
            (
                f"{name} subclass",
                period,
                position_case(**{name: Moment(*value.timetuple()[:6], tzinfo=UTC)}),
            ),
            (
                f"{name} named zero offset",
                period,
                position_case(**{name: value.replace(tzinfo=timezone(timedelta(0), "UTC"))}),
            ),
            (f"{name} other offset", period, position_case(**{name: value.astimezone(IST)})),
            (f"{name} ZoneInfo UTC", period, position_case(**{name: value.replace(tzinfo=zone)})),
            (
                f"{name} caller tzinfo",
                period,
                position_case(**{name: value.replace(tzinfo=CallerZone())}),  # ty: ignore[abstract-class-instantiation] - a caller's tzinfo the unit must never call
            ),
        ]
    return cases


class R4InputsAndExactTypes(Checks):
    def test_days_may_be_any_iterable_read_once(self) -> None:
        period, givens = base_range()
        days = [g.day() for g in givens]
        expected = self.composed(period, givens)
        counting = CountingIterable(days)
        for label, given in (
            ("list", list(days)),
            ("tuple", tuple(days)),
            ("iterator", iter(days)),
            ("generator", (day for day in days)),
            ("dict values", {1: days[0], 2: days[1]}.values()),
            ("deque", collections.deque(days)),
            ("counting", counting),
        ):
            with self.subTest(label):
                self.assertEqual(compose_steps_range(period=period, days=given), expected)
        self.assertEqual(counting.opened, 1)
        # One day, or none, in a set or frozenset.
        one = custom(D0, D0)
        for given in (set(days[:1]), frozenset(days[:1])):
            self.composed(one, givens[:1], days=given)
        for empty in ([], (), iter(()), set(), frozenset(), (day for day in ())):
            with self.subTest(empty=type(empty).__name__):
                self.composed(period, [], days=empty)

    def test_bare_values_and_mappings_are_refused(self) -> None:
        period, givens = base_range()
        day = givens[0].day()
        opened = []

        def recording(base):
            def iterate(self):
                opened.append(base.__name__)
                return base.__iter__(self)

            return type("Caller" + base.__name__.title(), (base,), {"__iter__": iterate})

        class CallerMapping(collections.abc.Mapping):
            def __getitem__(self, key):
                opened.append("getitem")
                raise KeyError(key)

            def __iter__(self):
                opened.append("mapping")
                return iter([day])

            def __len__(self):
                opened.append("len")
                return 1

        refused = [
            ("empty str", ""),
            ("str", "measured"),
            ("empty bytes", b""),
            ("bytes", b"\x01"),
            ("empty bytearray", bytearray()),
            ("bytearray", bytearray(b"\x01")),
            ("empty dict", {}),
            ("dict", {day: 1}),
            ("ordered dict", collections.OrderedDict()),
            ("mapping proxy", types.MappingProxyType({day: 1})),
            ("caller mapping", CallerMapping()),
            ("dict subclass", recording(dict)({day: 1})),
            ("str subclass", recording(str)("measured")),
            ("bytes subclass", recording(bytes)(b"\x01")),
            ("None", None),
            ("bare day", day),
            ("number", 5),
            ("float", 5.0),
            ("object", object()),
        ]
        for label, days in refused:
            with self.subTest(label):
                self.refused_before_range_checks(INVALID, period, days)
        self.assertEqual(opened, [])

    def test_inputs_must_have_exact_types(self) -> None:
        period, givens = base_range()
        self.composed(period, givens)
        # Exactly the expected types pass, including a selection policy, a zero offset that is the UTC object
        # itself, and decoded summaries.
        measured = givens[0]
        position = measured.summary.header.watermark.positions[0]
        utc_again = dataclasses.replace(
            position, receipt_time=position.receipt_time.replace(tzinfo=timezone(timedelta(0)))
        )
        accepted = [
            with_header(measured, source_selection_policy=7),
            with_header(
                measured,
                watermark=dataclasses.replace(
                    measured.summary.header.watermark, positions=(utc_again,)
                ),
            ),
            decoded(measured),
        ]
        for given in accepted:
            self.composed(period, with_day(givens, 0, given))
        cases = type_fault_cases()
        self.assertGreater(len(cases), 120)
        for label, bad_period, days in cases:
            with self.subTest(label):
                self.refused_before_range_checks(INVALID, bad_period, days)


# ---- R5 ----


class R5RangeChecks(Checks):
    def test_range_summary_is_summarize_ranges(self) -> None:
        period = custom(D0, D0 + timedelta(days=9))
        givens = [
            derived("measured", D0),
            built(DaySpec(D0 + timedelta(days=2), "partial", steps=99, first_id=21)),
            derived("unresolved", D0 + timedelta(days=5)),
            derived("missing", D0 + timedelta(days=7)),
        ]
        conditions = [
            ["superseded", "conflicted", "superseded"],
            ("refresh-failed",),
            {"conflicted", "superseded", "reconciliation-pending"},
            frozenset({"newer-evidence-pending", "refresh-failed", "reconciliation-failed"}),
        ]
        givens = [g.attached(c) for g, c in zip(givens, conditions, strict=True)]
        days = [g.day() for g in givens]
        returned = []

        def keep(real, kwargs):
            returned.append(real(**kwargs))
            return returned[-1]

        with summarize_replaced(keep) as calls:
            result = compose_steps_range(period=period, days=iter(days))
        self.check_result(result, period, givens)
        self.assertEqual(len(calls), 1)
        kwargs = calls[0]
        self.assertEqual(set(kwargs), {"measure", "record_type", "period", "days"})
        self.assertEqual((kwargs["measure"], kwargs["record_type"]), ("daily-steps", "steps"))
        self.assertIs(kwargs["period"], period)
        self.assertIs(type(kwargs["days"]), tuple)
        self.assertEqual(len(kwargs["days"]), len(days))
        for passed, day in zip(kwargs["days"], days, strict=True):
            self.assertIs(type(passed), RangeDay)
            self.assertIsNot(passed, day)
            self.assertIs(passed.summary, day.summary)
            self.assertIs(type(passed.publication_conditions), tuple)
            # A list or tuple as given; a set or frozenset in its iteration order, which is stable in this process.
            self.assertEqual(passed.publication_conditions, tuple(day.publication_conditions))
        self.assertIs(result.range_summary, returned[0])
        # An equal but distinct RangeSummary from summarize_range is the very object returned.
        copies = []

        def copy(result_):
            copies.append(dataclasses.replace(result_))
            return copies[-1]

        with summarize_replaced(returning(copy)):
            again = compose_steps_range(period=period, days=days)
        self.assertEqual(again, result)
        self.assertIs(again.range_summary, copies[0])

    def test_invalid_period_is_input_invalid(self) -> None:
        day = built(DaySpec(D0, steps=12, first_id=3)).day()
        # Builders' periods are accepted.
        today = date(2028, 3, 5)
        for period in (
            preset_period(7, today),
            preset_period(30, today),
            preset_period(90, today),
            last_year_period(today),
            calendar_year_period(2028, today),
            calendar_month_period(2028, 2, today),
            iso_week_period(2028, 9, today),
            custom_period(date(2027, 6, 1), today, today),
        ):
            with self.subTest(kind=period.kind):
                self.composed(period, [])
        bad = [
            RangePeriod("last-7-dates", D0, D0 + timedelta(days=3)),
            RangePeriod("last-30-dates", D0, D0 + timedelta(days=6)),
            RangePeriod("last-year", D0, D0 + timedelta(days=300)),
            RangePeriod("calendar-month", D0, D0 + timedelta(days=3)),
            RangePeriod("calendar-year", D0, D0 + timedelta(days=3)),
            RangePeriod("iso-week", D0, D0 + timedelta(days=1)),
            RangePeriod("custom", D0, D0 + timedelta(days=366)),
            RangePeriod("custom", D0 + timedelta(days=1), D0),
            RangePeriod("last-14-dates", D0, D0 + timedelta(days=13)),
            RangePeriod("", D0, D0),
            RangePeriod("Custom", D0, D0),
        ]
        for period in bad:
            for days in ([], [day]):
                with self.subTest(kind=period.kind, days=len(days)):
                    with summarize_replaced() as calls:
                        self.refused(INVALID, period, days)
                    self.assertEqual(len(calls), 1)

    def test_range_input_faults_are_input_invalid(self) -> None:
        period = custom(D0, D0 + timedelta(days=6))
        first = built(DaySpec(D0 + timedelta(days=1), steps=10, first_id=1))
        second = built(DaySpec(D0 + timedelta(days=3), steps=20, first_id=11))
        heart = built(
            DaySpec(
                D0 + timedelta(days=2),
                "missing",
                measure="heart-rate-summary",
                record_type="heart-rate",
                processor="interpret-heart-rate@1",
            )
        )
        cases = {
            "out of order": [second, first],
            "repeated": [first, first],
            "repeated decoded": [first, decoded(first)],
            "before the period": [built(DaySpec(D0 - timedelta(days=1), steps=5))],
            "after the period": [built(DaySpec(D0 + timedelta(days=7), steps=5))],
            "heart rate day": [first, heart],
            "wrong record type": [with_header(first, record_type="heart-rate")],
            "other measure": [with_header(first, measure="sleep-summary")],
            "later summary contract": [with_header(first, contract_version="summary-contract@2")],
            "unknown publication condition": [first.attached(["conflicted", "stale"])],
            "evidence condition as publication": [first.attached(("source-conflict",))],
            "unknown primary state": [
                with_header(built(DaySpec(D0, "missing")), primary_state="zero")
            ],
            "unknown evidence condition": [
                with_header(first, evidence_conditions=("synthetic-condition",))
            ],
        }
        for label, givens in cases.items():
            with self.subTest(label):
                with summarize_replaced() as calls:
                    self.refused(INVALID, period, [g.day() for g in givens])
                self.assertEqual(len(calls), 1)

    def test_range_summary_failures_are_translated(self) -> None:
        period, givens = base_range()
        days = [g.day() for g in givens]

        def exact(name):
            if name in range_summary_contract.FAILURES:
                return lambda: RangeSummaryFailure(name)
            return lambda: range_refusal(args=(name,))

        factories = [
            ("range-input-invalid", exact("range-input-invalid")),
            ("range-period-invalid", exact("range-period-invalid")),
            ("another name", exact("range-other-name")),
            ("a marker", exact(MARKER_TEXT)),
            ("this unit's unsupported name", exact(UNSUPPORTED)),
            ("this unit's invariant name", exact(INVARIANT)),
            ("disguised args", lambda: range_refusal(args=(MARKER_TEXT, MARKER_DATE))),
            (
                "disguised failure attribute",
                lambda: range_refusal(
                    args=(MARKER_TEXT, MARKER_DATE), failure=NamedFailure(INVARIANT)
                ),
            ),
            ("empty args", lambda: range_refusal(args=())),
            ("no failure attribute", lambda: range_refusal(delete_failure=True)),
            (
                "empty args and no failure attribute",
                lambda: range_refusal(args=(), delete_failure=True),
            ),
        ]
        for label, factory in factories:
            with self.subTest(exact=label):
                failure = self.assert_safe_failure(
                    INVALID, period, days, behaviour=raising(factory)
                )
                self.assertNotIsInstance(failure, RangeSummaryFailure)
        # An exactly typed refusal carrying a payload that records any use: classified by type alone.
        calls, armed = [], [False]

        class RecordingPayload:
            def _note(self, hook):
                if armed[0]:
                    calls.append(hook)

            def __getattribute__(self, name):
                object.__getattribute__(self, "_note")("__getattribute__")
                return object.__getattribute__(self, name)

            def __str__(self):
                object.__getattribute__(self, "_note")("__str__")
                return MARKER_TEXT

            def __repr__(self):
                object.__getattribute__(self, "_note")("__repr__")
                return MARKER_TEXT

            def __eq__(self, other):
                object.__getattribute__(self, "_note")("__eq__")
                return self is other

            def __hash__(self):
                object.__getattribute__(self, "_note")("__hash__")
                return id(self)

        for label in ("payload as the name", "payload in args"):
            with self.subTest(exact=label):
                payload = RecordingPayload()
                if label == "payload as the name":
                    refusal = range_refusal(args=(payload,), failure=payload)
                else:
                    refusal = range_refusal(args=(payload,))
                self.assertIs(type(refusal), RangeSummaryFailure)
                behaviour = raising(lambda: refusal)  # noqa: B023 - the closure runs within this loop iteration
                forbidden = input_objects(period, days) | {id(payload), id(refusal)}
                armed[0] = True
                try:
                    failure = self.captured(period, days, behaviour)
                finally:
                    armed[0] = False
                self.assertIs(behaviour.raised[-1], refusal)
                self.assertEqual(calls, [], "the unit used the refusal's payload")
                self.check_failure(failure, INVALID, forbidden)
        # The real refusal, too.
        heart = built(
            DaySpec(
                D0,
                "missing",
                measure="heart-rate-summary",
                record_type="heart-rate",
                processor="interpret-heart-rate@1",
            )
        )
        failure = self.assert_safe_failure(INVALID, period, [heart.day()])
        self.assertNotIsInstance(failure, RangeSummaryFailure)


# ---- R6 ----


class R6SupportedDerivationVersion(Checks):
    def test_only_derive_daily_steps_1_is_read(self) -> None:
        period = custom(D0, D0 + timedelta(days=4))
        good = [
            derived("measured", D0),
            built(DaySpec(D0 + timedelta(days=1), "partial", steps=55, first_id=21)),
        ]
        self.composed(period, good)
        day = D0 + timedelta(days=3)
        built_versions = (
            "derive-daily-steps@2",
            "derive-daily-steps@10",
            "derive-synthetic-steps@1",
            "derive-heart-rate-summary@1",
            "compose-steps-range@1",
        )
        cases = []
        for version in built_versions:
            cases.append(
                (
                    version,
                    built(DaySpec(day, "measured", steps=12, derivation=version, first_id=31)),
                )
            )
            # A body this unit could not read, under another version, is not read either.
            cases.append(
                (
                    version + " count body",
                    built(
                        DaySpec(
                            day, "measured", derivation=version, first_id=31, body=b'{"count":12}'
                        )
                    ),
                )
            )
        for version in (
            "Derive-daily-steps@1",
            "derive-daily-steps@1 ",
            "derive-daily-steps@01",
            "derive-daily-steps",
            "",
            "derive-daily-steps@1\x00",
        ):
            cases.append(
                (
                    repr(version),
                    with_header(
                        built(DaySpec(day, steps=12, first_id=31)), derivation_version=version
                    ),
                )
            )
        for label, given in cases:
            with self.subTest(label):
                self.assert_safe_failure(UNSUPPORTED, period, [g.day() for g in good + [given]])

    def test_unsupported_derivation_is_refused_on_any_day(self) -> None:
        period = custom(D0, D0 + timedelta(days=9))
        dates = dates_from(D0, 10)
        others = [
            derived("measured", dates[0]),
            derived("missing", dates[4]),
            built(DaySpec(dates[8], "partial", steps=7, first_id=81)).attached(["refresh-failed"]),
        ]
        for state in STATE_NAMES:
            for position, day in ((0, dates[2]), (1, dates[6]), (2, dates[9])):
                with self.subTest(state=state, position=position):
                    stranger = built(
                        DaySpec(day, state, derivation="derive-daily-steps@2", first_id=51)
                    )
                    givens = sorted(others + [stranger], key=lambda g: g.facts.local_date)
                    self.refused(UNSUPPORTED, period, [g.day() for g in givens])
                    self.refused(UNSUPPORTED, period, [decoded(g).day() for g in givens])
        # Every day of another version.
        strangers = [
            built(DaySpec(day, rng_state, derivation="derive-daily-steps@2", first_id=10 * k + 1))
            for k, (day, rng_state) in enumerate(zip(dates, STATE_NAMES, strict=False))
        ]
        self.refused(UNSUPPORTED, period, [g.day() for g in strangers])

    def test_processor_versions_are_not_checked(self) -> None:
        period = custom(D0, D0 + timedelta(days=5))
        givens = [
            built(DaySpec(D0, steps=100, processor="interpret-steps@2", first_id=1)),
            built(
                DaySpec(
                    D0 + timedelta(days=1),
                    "partial",
                    steps=200,
                    processor="interpret-steps@99",
                    first_id=11,
                )
            ),
            built(DaySpec(D0 + timedelta(days=2), "missing", processor="synthetic-processor@1")),
            built(
                DaySpec(D0 + timedelta(days=3), "failed", processor=MARKER_PROCESSOR, first_id=31)
            ),
            derived("measured", D0 + timedelta(days=4)),
            decoded(
                built(
                    DaySpec(
                        D0 + timedelta(days=5),
                        steps=300,
                        processor="interpret-steps@3",
                        first_id=51,
                    )
                )
            ),
        ]
        self.composed(period, givens)
        for given in givens:
            self.composed(period, [given])


# ---- R7 ----

BAD_BODIES = [
    b'{"steps": 5}',
    b'{ "steps":5}',
    b'{"steps":5 }',
    b' {"steps":5}',
    b'{"steps":5} ',
    b'{"steps":5}\n',
    b'\n{"steps":5}',
    b'{"steps":5}\x00',
    b'\xef\xbb\xbf{"steps":5}',
    '{"steps":5}'.encode("utf-16"),
    b'{"steps":05}',
    b'{"steps":00}',
    b'{"steps":+5}',
    b'{"steps":-5}',
    b'{"steps":-0}',
    b'{"steps":5.0}',
    b'{"steps":5.}',
    b'{"steps":5e0}',
    b'{"steps":5E0}',
    b'{"steps":5e+0}',
    b'{"steps":50e-1}',
    b'{"steps":1.5}',
    b'{"steps":1e+21}',
    b'{"steps":"5"}',
    b'{"steps":true}',
    b'{"steps":false}',
    b'{"steps":null}',
    b'{"steps":[5]}',
    b'{"steps":{"steps":5}}',
    b'{"steps":5,"steps":5}',
    b'{"steps":5,"steps":6}',
    b'{"steps":5,"count":5}',
    b'{"count":5,"steps":5}',
    b'{"count":5}',
    b'{"Steps":5}',
    b'{"st\\u0065ps":5}',
    b'{"steps\\u0000":5}',
    b"{}",
    b"[5]",
    b"5",
    b'"steps"',
    b"null",
    b"",
    b'{"steps":5}{"steps":5}',
    b'{"steps":0x5}',
    b'{"steps":5_000}',
    b'{"steps":NaN}',
    b'{"steps":Infinity}',
    b'{"steps":-Infinity}',
    '{"steps":５}'.encode(),
    '{"steps":٥}'.encode(),
    '{"steps":²}'.encode(),
    b'{"steps":5\xff}',
    b'{"steps":\xff5}',
    b"\xff",
    b'{"steps":5',
    b'{"steps":',
    b'{"steps"',
    b'"steps":5}',
    b"{steps:5}",
    b"{'steps':5}",
    b'{"steps":5,}',
    b'{"steps":5//}',
    b'{"steps":5/**/}',
    b'{"steps":1' + b"0" * 4999 + b"}",
    b'{"steps":' + b"9" * 100_000 + b"}",
    b'{"steps":0' + b"0" * 20 + b"}",
]


class R7ReadingBodies(Checks):
    def test_bodies_from_the_real_derivation_are_read(self) -> None:
        period = custom(D0, D0 + timedelta(days=len(DERIVED_KINDS) + 1))
        dates = dates_from(D0, len(DERIVED_KINDS))
        givens = [
            derived(kind, day, (1000 + k, 7 + k, 3))
            for k, (kind, day) in enumerate(zip(DERIVED_KINDS, dates, strict=True))
        ]
        self.composed(period, givens)
        self.composed(period, [decoded(g) for g in givens])
        # The unit reads bodies with its own code: its source reaches no private name of another package module.
        self.assertEqual(private_package_access(UNIT_SOURCE.read_text(encoding="utf-8")), [])
        # The check itself, resolved per scope: names bound to something else in a scope are not modules there, an
        # ambiguous binding is not refused, and every form of access through a module is.
        permitted = {
            "local failure": "from . import summary_contract\ndef op():\n    from . import range_summary_contract as failure\n    return failure.summarize_range\ndef boundary():\n    try:\n        pass\n    except Exception as failure:\n        failure.__context__ = None\n",
            "except _Refusal as state": "from . import summary_contract as state\nclass _Refusal(Exception): pass\ndef f():\n    try:\n        pass\n    except _Refusal as state:\n        return state._detail\n",
            "local reader in two functions + own private import": "from . import summary_contract as reader\ndef a(reader):\n    return reader._read\ndef b():\n    reader = object()\n    return reader._x\ndef c():\n    from .compose_steps_range import _Refusal\n    return _Refusal\n",
            "parameter reader": "from . import summary_contract as reader\ndef read(reader):\n    return reader._read(b'')\n",
            "own module alias": "from . import compose_steps_range as me\nx = me._Refusal\n",
            "ambiguous": "from . import summary_contract\nimport random\nif random.random():\n    x = summary_contract\nelse:\n    x = None\nx._encode\n",
            "for target shadows": "from . import summary_contract as sc\ndef f(items):\n    for sc in items:\n        sc._x\n",
            "with target shadows": "from . import summary_contract as sc\ndef f(m):\n    with m as sc:\n        sc._x\n",
            "walrus shadows": "from . import summary_contract as sc\ndef f(m):\n    (sc := m)\n    sc._x\n",
            "comprehension shadows": "from . import summary_contract as sc\ndef f(m):\n    return [sc._x for sc in m]\n",
            "class shadows": "from . import summary_contract as sc\ndef f():\n    class sc: _x = 1\n    return sc._x\n",
            "lambda param": "from . import summary_contract as sc\ng = lambda sc: sc._x\n",
            "match capture": "from . import summary_contract as sc\ndef f(v):\n    match v:\n        case sc:\n            return sc._x\n",
            "public only": "from . import summary_contract\nimport hashlib\nclass _Refusal(Exception): pass\ndef _read(b):\n    return _Refusal, hashlib._hashlib, summary_contract.MEASURES, getattr(summary_contract, 'PUBLICATION_CONDITIONS')\n",
            "import of non-module shadows": "from . import summary_contract as sc\ndef f():\n    from json import loads as sc\n    return sc._x\n",
        }
        refused = {
            "sc alias": "from . import summary_contract\nsc = summary_contract\nsc._encode({})\n",
            "_SC alias": "from . import summary_contract\n_SC = summary_contract\ndef f():\n    return _SC._encode({})\n",
            "import_module alias": "from importlib import import_module as _load_module\n_load_module('activity_tracker_portal._interpret_projection_json')\n",
            "importlib as il": "import importlib as il\nil.import_module('activity_tracker_portal._interpret_projection_json')\n",
            "private name import": "from .summary_contract import _encode",
            "private name import abs": "from activity_tracker_portal.summary_contract import _load_object as load",
            "private module import": "from . import _interpret_projection_json",
            "from private module": "from ._interpret_projection_json import _number",
            "import private module": "import activity_tracker_portal._interpret_projection_json",
            "attr": "from . import summary_contract\nsummary_contract._encode({})",
            "alias attr": "from . import summary_contract as sc\nsc._load_object(b'')",
            "abs alias": "from activity_tracker_portal import summary_contract as sc\nsc._encode",
            "qualified": "import activity_tracker_portal.summary_contract\nactivity_tracker_portal.summary_contract._encode",
            "import as": "import activity_tracker_portal.summary_contract as sc\nsc._encode",
            "getattr": "from . import summary_contract\ngetattr(summary_contract, '_encode')",
            "vars": "from . import summary_contract\nvars(summary_contract)['_encode']",
            "__dict__": "from . import summary_contract\nsummary_contract.__dict__['_encode']",
            "importlib": "import importlib\nimportlib.import_module('activity_tracker_portal._interpret_projection_json')",
            "importlib relative": "import importlib\nimportlib.import_module('._interpret_projection_json', 'activity_tracker_portal')",
            "__import__": "__import__('activity_tracker_portal._interpret_projection_json')",
            "range private": "from . import range_summary_contract\nrange_summary_contract._checked_period_dates",
            "derive private": "from . import derive_daily_steps\nderive_daily_steps._Refusal",
            "inner function": "from . import summary_contract\ndef f():\n    def g():\n        return summary_contract._encode\n    return g\n",
            "global": "from . import summary_contract\nsc = summary_contract\ndef f():\n    global sc\n    return sc._encode\n",
            "method in class": "from . import summary_contract\nclass C:\n    def m(self):\n        return summary_contract._encode\n",
            "local import": "def f():\n    from . import summary_contract as sc\n    return sc._encode\n",
            "chained alias": "from . import summary_contract\na = summary_contract\nb = a\nb._encode\n",
            "class body": "from . import summary_contract\nclass C:\n    x = summary_contract._encode\n",
            "comprehension": "from . import summary_contract\ny = [summary_contract._encode for _ in range(1)]\n",
            "package attr private": "import activity_tracker_portal\nactivity_tracker_portal._interpret_projection_json\n",
        }
        new_permitted = {
            "stdlib relative import, keyword package": "from importlib import import_module\n_compiler = import_module('._compiler', package='re')\n_compiler._x\n",
            "stdlib relative import, positional package (HR C07)": "import importlib\nparser = importlib.import_module('._parser', 're')\nparser._parse\n",
            "relative import, package unknown": "import importlib\nm = importlib.import_module('._x', __package__)\nm._y\n",
            "class body reads the outer helper before a later alias (HR C06)": "class _Reader:\n    @staticmethod\n    def _digest(b):\n        return b\nreader = _Reader()\nclass Composer:\n    digest = staticmethod(reader._digest)\n    from . import summary_contract as reader\n",
            "class body calls a global helper before a later import (Weight X11)": "class _Helper:\n    def _weight(self):\n        return 1\nsummary = _Helper()\nclass Series:\n    unit = summary._weight()\n    from . import summary_contract as summary\n",
            "nonlocal rebinding to the unit's reader (Sleep)": "from . import summary_contract as _summary\nclass _Decimal:\n    def _read(self, t):\n        return t\ndef _ns(text):\n    reader = _summary\n    def parse():\n        nonlocal reader\n        reader = _Decimal()\n        return reader._read(text)\n    return parse()\n",
            "nonlocal rebinding, used in the outer function after the call": "from . import summary_contract\nclass _Own:\n    def _read(self, t):\n        return t\ndef compose(text):\n    reader = summary_contract\n    def install():\n        nonlocal reader\n        reader = _Own()\n    install()\n    return reader._read(text)\n",
            "global rebinding to the unit's reader": "from . import summary_contract\nclass _Own:\n    def _read(self, t):\n        return t\nreader = summary_contract\ndef install():\n    global reader\n    reader = _Own()\ndef compose(text):\n    return reader._read(text)\n",
            "global rebinding, used after it": "from . import summary_contract\nclass _Own:\n    def _read(self, t):\n        return t\nreader = summary_contract\ndef compose(text):\n    global reader\n    reader = _Own()\n    return reader._read(text)\n",
        }
        new_refused = {
            "literal private keyword (Steps)": "from importlib import import_module\ncanonical = import_module(name='activity_tracker_portal._interpret_projection_json').canonical_bytes\n",
            "keyword name (HR M01)": "import importlib\nimportlib.import_module(name='activity_tracker_portal._interpret_projection_json')\n",
            "builtins __import__ alias (HR M02)": "from builtins import __import__ as _load\n_load('activity_tracker_portal._interpret_projection_json')\n",
            "builtins module __import__": "import builtins\nbuiltins.__import__('activity_tracker_portal._interpret_projection_json', fromlist=['x'])\n",
            "keyword private module (Weight X12)": "from importlib import import_module\n_m = import_module(name='activity_tracker_portal._interpret_projection_json')\n",
            "keyword import of a public module, then private read (Weight X18)": "from importlib import import_module\nsc = import_module(name='activity_tracker_portal.summary_contract')\nsc._encode({})\n",
            "__import__ fromlist binding, then private read": "sc = __import__('activity_tracker_portal.summary_contract', fromlist=['x'])\nsc._encode\n",
            "__import__ without fromlist binds the package": "pkg = __import__('activity_tracker_portal.summary_contract')\npkg.summary_contract._encode\n",
            "relative import against the package": "import importlib\nimportlib.import_module('._interpret_projection_json', 'activity_tracker_portal')\n",
            "relative import against a submodule, two dots": "import importlib\nimportlib.import_module('.._interpret_projection_json', package='activity_tracker_portal.summary_contract')\n",
            "relative __import__ with globals()": "__import__('_interpret_projection_json', globals(), None, ['x'], 1)\n",
            "nonlocal import then private call (Sleep)": "def _publication(given):\n    reader = None\n    def ordered():\n        nonlocal reader\n        from . import summary_contract as reader\n        return reader._condition_names(given, reader.PUBLICATION_CONDITIONS)\n    return ordered()\n",
            "nonlocal alias then private call (Sleep reverse)": "from . import summary_contract as _summary\ndef f(cs):\n    reader = None\n    def normalize():\n        nonlocal reader\n        reader = _summary\n        return reader._condition_names(cs, ())\n    return normalize()\n",
            "global import then private call": "reader = None\ndef load(x):\n    global reader\n    from . import summary_contract as reader\n    return reader._condition_names(x, ())\n",
            "global alias then private call": "from . import summary_contract as _summary\nreader = None\ndef load(x):\n    global reader\n    reader = _summary\n    return reader._condition_names(x, ())\n",
            "class body after its own alias": "from . import summary_contract\nclass C:\n    sc = summary_contract\n    x = sc._encode\n",
        }
        r4_permitted = {
            "nonlocal rebinding inside a condition (Steps)": "from . import summary_contract\nclass _Own:\n    def _read(self, s):\n        return s\ndef compose(s):\n    reader = summary_contract\n    def install():\n        nonlocal reader\n        reader = _Own()\n        return True\n    if install():\n        return reader._read(s)\n",
            "write in try, use in finally (Steps)": "from . import summary_contract\nclass _Own:\n    def _read(self, s):\n        return s\ndef compose(s):\n    reader = summary_contract\n    try:\n        reader = _Own()\n    finally:\n        return reader._read(s)\n",
            "own module through a relative __import__ with globals() (Steps, Sleep)": "this = __import__('compose_steps_range', globals(), None, ['_read'], 1)\nthis._read(b'')\n",
            "own module through a relative __import__ with a literal anchor": "this = __import__('compose_steps_range', {'__package__': 'activity_tracker_portal'}, None, ['_read'], 1)\nthis._read(b'')\n",
            "own module through a relative import_module": "import importlib\nthis = importlib.import_module('.compose_steps_range', 'activity_tracker_portal')\nthis._read(b'')\n",
            "own module through a relative __import__ without fromlist": "this = __import__('compose_steps_range', {'__package__': 'activity_tracker_portal'}, level=1)\nthis._vectors\n",
            "intervening call rebinds a nonlocal (Heart Rate D01, Sleep)": "from . import summary_contract\nclass _Own:\n    def _digest(self):\n        return 1\ndef compose():\n    reader = None\n    def rebind():\n        nonlocal reader\n        reader = _Own()\n    def run():\n        nonlocal reader\n        reader = summary_contract\n        rebind()\n        return reader._digest()\n    return run()\n",
            "intervening call rebinds a global (Heart Rate D03)": "from . import summary_contract\nclass _Own:\n    def _digest(self):\n        return 1\nreader = summary_contract\ndef rebind():\n    global reader\n    reader = _Own()\nrebind()\ndigest = reader._digest()\n",
            "class nested in a function binds later (Heart Rate D05)": "class _Own:\n    def _digest(self):\n        return 1\nreader = _Own()\ndef build():\n    from . import summary_contract as reader\n    class C:\n        digest = reader._digest\n        reader = None\n    return C, reader.MEASURES\n",
            "class alias saved before a later class import (Weight C01)": "class _Own:\n    def _sha(self):\n        return 1\nreader = _Own()\nclass C:\n    saved = reader\n    from . import summary_contract as reader\n    helper = saved._sha\n",
            "conditional class import never runs (Weight C02)": "class _Own:\n    def _sha(self):\n        return 1\nreader = _Own()\nclass C:\n    if False:\n        from . import summary_contract as reader\n    helper = reader._sha\n",
            "nested class rebinds a global (Weight C03)": "from . import summary_contract\nclass _Own:\n    def _sha(self):\n        return 1\nreader = summary_contract\ndef f():\n    global reader\n    class C:\n        global reader\n        reader = _Own()\n    return reader._sha()\n",
        }
        r4_refused = {
            "private submodule in a literal fromlist (Heart Rate D06, Weight M01)": "__import__('activity_tracker_portal', fromlist=('_interpret_projection_json',))\n",
            "private submodule in a literal fromlist (Sleep)": "__import__('activity_tracker_portal', fromlist=('_interpret_nested_time',))\n",
            "private attribute in a literal fromlist": "__import__('activity_tracker_portal.summary_contract', fromlist=['_encode'])\n",
            "private attribute through builtins in a literal fromlist": "import builtins\nbuiltins.__import__('activity_tracker_portal.summary_contract', None, None, ('_encode',), 0)\n",
            "relative private module with a literal globals anchor": "__import__('_interpret_projection_json', {'__package__': 'activity_tracker_portal'}, None, ['x'], 1)\n",
            "vars get with a private key": "from . import summary_contract\nvars(summary_contract).get('_encode')\n",
            "__dict__ get with a private key": "from . import summary_contract\nsummary_contract.__dict__.get('_encode')\n",
            "delattr with a private name": "from . import summary_contract\ndelattr(summary_contract, '_encode')\n",
            "fully qualified without an import": "activity_tracker_portal.summary_contract._encode\n",
        }
        # Round 5: one source per Python binding form, each of which makes `sc` uncertain; literal shapes; builtins.
        FORMS = {
            "assignment": "sc = 1",
            "tuple assignment": "sc, other = 1, 2",
            "starred assignment": "first, *sc = [1, 2]",
            "list assignment": "[sc, other] = [1, 2]",
            "annotated assignment": "sc: int = 1",
            "bare annotation": "sc: int",
            "augmented assignment": "sc += 1",
            "for": "for sc in []:\n    pass",
            "async for": "async def f(g):\n    async for sc in g:\n        pass",
            "with": "with m() as sc:\n    pass",
            "with tuple": "with m() as (sc, other):\n    pass",
            "async with": "async def f(m):\n    async with m as sc:\n        pass",
            "except": "try:\n    pass\nexcept Exception as sc:\n    pass",
            "except star": "try:\n    pass\nexcept* ValueError as sc:\n    pass",
            "walrus": "(sc := 1)",
            "comprehension": "[1 for sc in range(2)]",
            "generator": "list(1 for sc in range(2))",
            "set comprehension": "{1 for sc in range(2)}",
            "dict comprehension": "{1: 1 for sc in range(2)}",
            "def": "def sc():\n    pass",
            "async def": "async def sc():\n    pass",
            "class": "class sc:\n    pass",
            "lambda parameter": "f = lambda sc: sc",
            "positional-only parameter": "def f(sc, /):\n    pass",
            "parameter": "def f(sc):\n    pass",
            "*args": "def f(*sc):\n    pass",
            "keyword-only parameter": "def f(*, sc):\n    pass",
            "**kwargs": "def f(**sc):\n    pass",
            "lambda *args": "f = lambda *sc: 0",
            "import": "import json as sc",
            "import dotted": "import sc.json",
            "from import": "from json import loads as sc",
            "global": "def f():\n    global sc",
            "nonlocal": "def f():\n    sc = 1\n    def g():\n        nonlocal sc",
            "del": "del sc",
            "match capture": "match 1:\n    case sc:\n        pass",
            "match star": "match []:\n    case [*sc]:\n        pass",
            "match mapping rest": "match {}:\n    case {**sc}:\n        pass",
            "match as": "match 1:\n    case 1 as sc:\n        pass",
            "type alias": "type sc = int",
            "function type parameter": "def f[sc]():\n    pass",
            "class type parameter": "class C[sc]:\n    pass",
            "param spec": "def f[**sc]():\n    pass",
            "type var tuple": "def f[*sc]():\n    pass",
            "type alias parameter": "type A[sc] = list[sc]",
        }
        r5_permitted = {
            f"binding form: {k}": "from . import summary_contract as sc\n" + v + "\nsc._encode\n"
            for k, v in FORMS.items()
        }
        r5_permitted.update(
            {
                "anchor overlaid by an unpack (Steps)": "anchor = {}\nthis = __import__('compose_steps_range', {'__package__': 'activity_tracker_portal', **anchor}, None, ['_read'], 1)\nthis._read(b'')\n",
                "scalar fromlist (Steps)": "__import__('hashlib', fromlist=False)\n",
                "scalar fromlist on a package module": "__import__('activity_tracker_portal.summary_contract', fromlist=False)\n",
                "keyword unpack (Heart Rate)": "options = {'name': 'activity_tracker_portal._interpret_projection_json'}\n__import__(**options)\n",
                "positional unpack": "args = ['activity_tracker_portal._interpret_projection_json']\nimport importlib\nimportlib.import_module(*args)\n",
                "computed fromlist": "names = ['_interpret_projection_json']\n__import__('activity_tracker_portal', fromlist=names)\n",
                "computed globals value": "pkg = 'activity_tracker_portal'\n__import__('_interpret_projection_json', {'__package__': pkg}, None, ['x'], 1)\n",
                "rebound getattr": "from . import summary_contract\ndef getattr(owner, name):\n    return None\ngetattr(summary_contract, '_encode')\n",
                "rebound vars": "from . import summary_contract\nvars = dict\nvars(summary_contract)['_encode']\n",
                "rebound __import__": "def __import__(name, *rest):\n    return None\n__import__('activity_tracker_portal._interpret_projection_json')\n",
                "declared dependencies, statically and dynamically": "from . import derive_daily_steps, range_summary_contract, summary_contract\nimport activity_tracker_portal.summary_contract\nimport importlib\nimportlib.import_module('activity_tracker_portal.range_summary_contract')\n__import__('activity_tracker_portal', fromlist=('derive_daily_steps', 'summary_contract'))\n",
            }
        )
        r5_refused = {
            "private encoder beside a subscript target (Steps)": "from . import summary_contract\nreaders = {}\nreaders[summary_contract.HealthSummary] = 1\nsummary_contract._encode({})\n",
            "private encoder beside an attribute target": "from . import summary_contract\nclass Box:\n    pass\nbox = Box()\nbox.summary_contract = 1\nsummary_contract._encode({})\n",
            "private encoder beside a subscript deletion": "from . import summary_contract\nreaders = {}\ndel readers[summary_contract.HealthSummary]\nsummary_contract._encode({})\n",
            "getattr from builtins (Heart Rate P02)": "from . import summary_contract\nfrom builtins import getattr as fetch\nfetch(summary_contract, '_encode')\n",
            "getattr through the builtins module": "from . import summary_contract\nimport builtins\nbuiltins.getattr(summary_contract, '_encode')\n",
            "getattr through an assigned alias (Heart Rate P03)": "from . import summary_contract\nfetch = getattr\nfetch(summary_contract, '_encode')\n",
            "vars from builtins": "from . import summary_contract\nfrom builtins import vars as namespace\nnamespace(summary_contract)['_encode']\n",
            "__import__ through an assigned alias": "load = __import__\nload('activity_tracker_portal._interpret_projection_json')\n",
            "__import__ through the builtins module alias": "import builtins as b\nb.__import__('activity_tracker_portal._interpret_projection_json')\n",
            "undeclared module in a literal fromlist (Weight V01)": "__import__('activity_tracker_portal', fromlist=['interpret_steps'])\n",
            "private module in a literal set fromlist": "__import__('activity_tracker_portal', fromlist={'_interpret_projection_json'})\n",
            "undeclared module, statically": "from . import interpret_steps\n",
            "undeclared module, absolute": "import activity_tracker_portal.interpret_steps\n",
            "name from an undeclared module": "from .interpret_steps import PROCESSOR\n",
            "undeclared module through import_module": "import importlib\nimportlib.import_module('activity_tracker_portal.interpret_steps')\n",
            "undeclared module through a relative import_module": "import importlib\nimportlib.import_module('.operational_store', package='activity_tracker_portal')\n",
        }
        permitted.update(new_permitted)
        permitted.update(r4_permitted)
        permitted.update(r5_permitted)
        refused.update(new_refused)
        refused.update(r4_refused)
        refused.update(r5_refused)
        # Refused in earlier rounds by modelling scope and execution order; under the certainty-only rule their names
        # are uncertain, or their anchor is not a literal, so the check says nothing and they are left to review.
        deferred = {
            label: refused.pop(label)
            for label in (
                "global",
                "relative __import__ with globals()",
                "nonlocal import then private call (Sleep)",
                "nonlocal alias then private call (Sleep reverse)",
                "global import then private call",
                "global alias then private call",
            )
        }
        for label, source in deferred.items():
            with self.subTest(deferred=label):
                self.assertEqual(private_package_access(source), [])
        for label, source in permitted.items():
            with self.subTest(permitted=label):
                self.assertEqual(private_package_access(source), [])
        for label, source in refused.items():
            with self.subTest(refused=label):
                self.assertNotEqual(private_package_access(source), [])
        # Single-record days at the processor's count bounds, and sums near the top of its range.
        for counts in (
            (1, 1, 1),
            (interpret_steps.COUNT_MAX, interpret_steps.COUNT_MAX, 1),
            (interpret_steps.COUNT_MIN, interpret_steps.COUNT_MAX, 1),
            (999_983, 1, 1),
        ):
            with self.subTest(counts=counts):
                self.composed(
                    period,
                    [
                        derived("measured", dates[3], counts),
                        derived("partial-overlap", dates[5], counts),
                    ],
                )

    def test_body_must_match_its_header_digest(self) -> None:
        period, givens = base_range()
        measured = givens[0]
        body = cast(bytes, measured.summary.body_bytes)
        digest = cast(str, measured.summary.header.body_sha256)
        other = steps_body(4322)
        cases = {
            "body of another total": rebodied(measured, other, digest=False),
            "digest of another body": with_header(measured, body_sha256=sha(other)),
            "upper-case digest": with_header(measured, body_sha256=digest.upper()),
            "digest with a space": with_header(measured, body_sha256=digest + " "),
            "short digest": with_header(measured, body_sha256=digest[:-1]),
            "empty digest": with_header(measured, body_sha256=""),
            "no digest": with_header(measured, body_sha256=None),
            "sha-1 digest": with_header(measured, body_sha256=hashlib.sha1(body).hexdigest()),
            "digest of the spaced body": with_header(measured, body_sha256=sha(b'{"steps": 4321}')),
            "no body": rebodied(measured, None, digest=False),
            "no body or digest": rebodied(measured, None),
            "empty body": rebodied(measured, b"", digest=False),
        }
        for label, given in cases.items():
            with self.subTest(label):
                self.assert_safe_failure(
                    INVALID, period, [g.day() for g in with_day(givens, 0, given)]
                )
        for label, given in cases.items():
            with self.subTest(label, decoded_neighbours=True):
                self.refused(INVALID, period, [given.day(), decoded(givens[1]).day()])

    def test_body_must_be_the_canonical_steps_object(self) -> None:
        period, givens = base_range()
        partial = built(DaySpec(D0, "partial", steps=5, first_id=11))
        for body in BAD_BODIES:
            for base in (givens[0], partial):
                with self.subTest(body=body[:40], state=base.facts.state):
                    self.refused(
                        INVALID,
                        period,
                        [g.day() for g in with_day(givens, 0, rebodied(base, body))],
                    )
        # The ones summary-contract@1 itself accepts, through build_summary and decode_summary.
        for body in (
            b'{"steps":1.5}',
            b'{"steps":1e+21}',
            b'{"steps":"5"}',
            b'{"steps":true}',
            b'{"steps":-5}',
            b'{"count":5}',
            b'{"steps":5,"x":1}',
            b'{"steps":[5]}',
            b"{}",
            b'{"steps":null}',
        ):
            with self.subTest(built=body):
                given = built(DaySpec(D0, steps=5, first_id=11, body=body))
                self.refused(INVALID, period, [given.day(), givens[1].day()])
                self.refused(INVALID, period, [decoded(given).day(), givens[1].day()])
        # Spellings a JSON parser or int() would raise on are this unit's input-invalid, never invariant-violated.
        for body in (
            b'{"steps":5\xff}',
            b'{"steps":5',
            b'{"steps":5,"steps":5}',
            b'{"steps":1' + b"0" * 4999 + b"}",
            b'{"steps":' + b"9" * 100_000 + b"}",
            '{"steps":５}'.encode(),
        ):
            with self.subTest(hygiene=body[:20]):
                self.assert_safe_failure(
                    INVALID,
                    period,
                    [g.day() for g in with_day(givens, 0, rebodied(givens[0], body))],
                )

    def test_body_total_bounds_are_exact(self) -> None:
        period = custom(D0, D0 + timedelta(days=1))
        for total in (1, 2, 9, 10, 99, 100_000, 10**15, 10**15 + 1, SAFE - 1, SAFE):
            with self.subTest(total=total):
                given = built(DaySpec(D0, steps=total, first_id=11))
                self.composed(period, [given])
                self.composed(period, [decoded(given)])
        refused = {
            "zero": steps_body(0),
            "2^53": steps_body(SAFE + 1),
            "2^53 + 1": steps_body(SAFE + 2),
            "largest 16 digits": steps_body(10**16 - 1),
            "17 digits": steps_body(10**16),
            "20 digits": steps_body(10**19 + 7),
            "4301 digits": b'{"steps":1' + b"0" * 4300 + b"}",
        }
        for label, body in refused.items():
            with self.subTest(label):
                self.assert_safe_failure(
                    INVALID,
                    period,
                    [rebodied(built(DaySpec(D0, steps=3, first_id=11)), body).day()],
                )
        # 2^53 passes summary-contract@1 but not this unit.
        self.refused(
            INVALID, period, [built(DaySpec(D0, first_id=11, body=steps_body(SAFE + 1))).day()]
        )

    def test_day_without_value_must_have_no_body(self) -> None:
        period = custom(D0, D0 + timedelta(days=2))
        measured = built(DaySpec(D0 + timedelta(days=1), steps=8, first_id=21))
        for state in NO_VALUE_STATES:
            plain = built(DaySpec(D0, state, first_id=1))
            self.composed(period, [plain, measured])
            cases = {
                "body and digest": rebodied(plain, steps_body(5)),
                "body only": rebodied(plain, steps_body(5), digest=False),
                "digest only": with_header(plain, body_sha256=sha(steps_body(5))),
                "empty body": rebodied(plain, b""),
                "digest of nothing": with_header(plain, body_sha256=sha(b"")),
                "empty digest": with_header(plain, body_sha256=""),
                "a measured day's body": with_summary(
                    with_header(measured, primary_state=state, local_date=D0)
                ),
            }
            for label, given in cases.items():
                with self.subTest(state=state, case=label):
                    self.assert_safe_failure(INVALID, period, [given.day(), measured.day()])


# ---- R8 ----


class R8RangeTotal(Checks):
    def test_total_is_the_exact_sum_of_valued_dates(self) -> None:
        for seed in range(12):
            with self.subTest(seed=seed):
                rng = random.Random(1000 + seed)
                count = rng.choice((7, 30, 45, 90))
                first = D0 + timedelta(days=rng.randint(0, 400))
                period = custom(first, first + timedelta(days=count - 1))
                givens = random_givens(
                    rng,
                    dates_from(first, count),
                    density=rng.choice((0.3, 0.75, 1.0)),
                    big=seed % 3 == 0,
                )
                result = self.composed(period, givens)
                self.assertEqual(result.total_steps, expected_total(givens))
                self.assertEqual(
                    sum(d.steps for d in result.days if d.steps is not None),
                    result.total_steps or 0,
                )

    def test_partial_dates_add_their_whole_body(self) -> None:
        period = custom(D0, D0 + timedelta(days=6))
        dates = dates_from(D0, 7)
        givens = [
            derived("partial-failed", dates[0], (4000, 3000, 1)),
            derived("partial-crossing", dates[1], (250, 9000, 1)),
            derived("partial-overlap", dates[2], (31, 600, 700)),
            built(
                DaySpec(
                    dates[3],
                    "partial",
                    frozenset({"unallocatable-interval", "selection-unresolved"}),
                    steps=8_888,
                    first_id=31,
                )
            ),
            built(
                DaySpec(
                    dates[4],
                    "partial",
                    frozenset({"source-conflict"}),
                    steps=1,
                    first_id=41,
                    extra=("failed", "quarantined", "policy-pending"),
                )
            ),
        ]
        result = self.composed(period, givens)
        # The model's total is the plan's contributing counts only: 4000 + 250 + 31 + 8888 + 1.
        self.assertEqual(result.total_steps, 4000 + 250 + 31 + 8_888 + 1)
        only_partial = self.composed(period, givens[:1])
        self.assertEqual(only_partial.total_steps, 4000)

    def test_dates_with_publication_conditions_add(self) -> None:
        period = custom(D0, D0 + timedelta(days=len(PUBLICATION_NAMES)))
        dates = dates_from(D0, len(PUBLICATION_NAMES) + 1)
        givens = []
        for k, name in enumerate(PUBLICATION_NAMES):
            base = (
                derived("measured", dates[k], (100 + k, 1, 1))
                if k % 2
                else built(DaySpec(dates[k], "partial", steps=1000 * (k + 1), first_id=10 * k + 1))
            )
            givens.append(base.attached([name]))
        givens.append(
            built(DaySpec(dates[-1], steps=5, first_id=99)).attached(list(PUBLICATION_NAMES))
        )
        result = self.composed(period, givens)
        self.assertEqual(result.total_steps, sum(cast(int, g.facts.steps) for g in givens))
        self.assertFalse(result.range_summary.complete)

    def test_dates_without_value_add_nothing(self) -> None:
        period = custom(D0, D0 + timedelta(days=13))
        dates = dates_from(D0, 14)
        givens = [built(DaySpec(dates[0], steps=21, first_id=1))]
        givens += [
            built(DaySpec(dates[1 + k], state, first_id=10 * k + 11))
            for k, state in enumerate(NO_VALUE_STATES)
        ]
        givens += [
            derived(kind, dates[7 + k])
            for k, kind in enumerate(
                ("missing", "unresolved", "quarantined", "policy-pending", "failed", "conflict")
            )
        ]
        result = self.composed(period, givens)
        self.assertEqual(result.total_steps, 21)
        self.assertEqual(result.range_summary.absent_dates, (dates[6], dates[13]))

    def test_largest_range_total_is_exact(self) -> None:
        period = calendar_year_period(2028, date(2029, 1, 1))
        dates = model_dates(period.first_date, period.last_date)
        self.assertEqual(len(dates), 366)
        givens = [built(DaySpec(day, steps=SAFE, first_id=1)) for day in dates]
        result = self.composed(period, givens)
        self.assertIs(type(result.total_steps), int)
        self.assertEqual(result.total_steps, 366 * (2**53 - 1))
        self.assertEqual(result.total_steps, 3_296_634_927_235_202_706)
        self.assertTrue(result.range_summary.complete)
        # Ones after the largest total would vanish in binary64 arithmetic.
        mixed = [built(DaySpec(dates[0], steps=SAFE, first_id=1))] + [
            built(DaySpec(day, steps=1, first_id=1)) for day in dates[1:]
        ]
        result = self.composed(period, mixed)
        self.assertEqual(result.total_steps, SAFE + 365)
        self.assertEqual(
            functools.reduce(
                lambda total, day: total + float(cast(int, day.steps)), result.days, 0.0
            ),
            2.0**53,
        )


# ---- R9 ----


class R9NoValueIsNotZero(Checks):
    def test_range_without_value_has_no_total(self) -> None:
        period = custom(D0, D0 + timedelta(days=9))
        dates = dates_from(D0, 10)
        cases = {
            "no days": [],
            "every state without a value": [
                built(DaySpec(dates[k], state, first_id=10 * k + 1))
                for k, state in enumerate(NO_VALUE_STATES)
            ],
            "derived without a value": [
                derived(kind, dates[k])
                for k, kind in enumerate(
                    ("missing", "unresolved", "quarantined", "policy-pending", "failed", "conflict")
                )
            ],
            "missing with conditions": [
                built(DaySpec(dates[0], "missing")).attached(["refresh-failed"])
            ],
        }
        for label, givens in cases.items():
            with self.subTest(label):
                result = self.composed(period, givens)
                self.assertIsNone(result.total_steps)
                self.assertTrue(all(day.steps is None for day in result.days))
                self.assertEqual(result.range_summary.valued_dates, ())

    def test_zero_steps_body_is_refused(self) -> None:
        period = custom(D0, D0 + timedelta(days=2))
        zero = built(DaySpec(D0, first_id=1, body=b'{"steps":0}'))
        partial_zero = built(DaySpec(D0, "partial", first_id=1, body=b'{"steps":0}'))
        other = built(DaySpec(D0 + timedelta(days=1), steps=5, first_id=11))
        for given in (zero, partial_zero, decoded(zero)):
            with self.subTest(state=given.facts.state):
                self.assert_safe_failure(INVALID, period, [given.day()])
                self.refused(INVALID, period, [given.day(), other.day()])


# ---- R10 ----


class R10OneEntryPerGivenDay(Checks):
    def test_one_entry_per_given_day(self) -> None:
        for seed in range(6):
            with self.subTest(seed=seed):
                rng = random.Random(500 + seed)
                period = custom(D0, D0 + timedelta(days=29))
                givens = random_givens(rng, dates_from(D0, 30), density=rng.choice((0.2, 0.6, 0.9)))
                result = self.composed(period, givens)
                self.assertEqual(len(result.days), len(givens))
                entry_dates = [day.local_date for day in result.days]
                self.assertEqual(entry_dates, sorted(entry_dates))
                absent = set(result.range_summary.absent_dates)
                self.assertEqual(
                    entry_dates,
                    [d for d in model_dates(D0, D0 + timedelta(days=29)) if d not in absent],
                )
                self.assertEqual(
                    [d.local_date for d in result.days if d.steps is not None],
                    list(result.range_summary.valued_dates),
                )
                # R12's representation of a composed result: the four counts, in order.
                rest = repr(result).replace(V1, "").replace("daily-steps", "")
                self.assertEqual(
                    re.findall(r"\d+", rest),
                    [
                        str(30),
                        str(len(givens)),
                        str(len(result.range_summary.valued_dates)),
                        str(len(absent)),
                    ],
                )

    def test_entries_carry_state_conditions_and_steps(self) -> None:
        period = custom(D0, D0 + timedelta(days=11))
        dates = dates_from(D0, 12)
        givens = [
            built(
                DaySpec(
                    dates[0],
                    "measured",
                    frozenset({"duplicate-grouped", "inferred-attribution"}),
                    steps=42,
                    first_id=1,
                )
            ).attached(["superseded", "conflicted", "superseded"]),
            built(
                DaySpec(dates[1], "partial", frozenset(EVIDENCE_NAMES), steps=7, first_id=11)
            ).attached({"refresh-failed", "reconciliation-pending"}),
            derived("partial-crossing", dates[2]).attached(frozenset({"newer-evidence-pending"})),
            built(DaySpec(dates[3], "missing")).attached(("reconciliation-failed", "conflicted")),
            built(
                DaySpec(
                    dates[4],
                    "unresolved",
                    frozenset({"equal-time-conflict", "source-conflict"}),
                    first_id=41,
                )
            ),
            derived("unresolved", dates[5]).attached(list(reversed(PUBLICATION_NAMES))),
            built(DaySpec(dates[6], "failed", frozenset({"classification-conflict"}), first_id=61)),
            derived("quarantined", dates[7]),
            built(
                DaySpec(
                    dates[8], "policy-pending", frozenset({"selection-unresolved"}), first_id=81
                )
            ),
            decoded(derived("measured", dates[10], (1, 2, 3))).attached(["refresh-failed"] * 3),
        ]
        result = self.composed(period, givens)
        self.assertEqual(result.days[0].publication_conditions, ("conflicted", "superseded"))
        self.assertEqual(
            result.days[0].evidence_conditions, ("duplicate-grouped", "inferred-attribution")
        )
        self.assertEqual(result.days[5].publication_conditions, PUBLICATION_NAMES)
        self.assertEqual(result.days[9].publication_conditions, ("refresh-failed",))
        self.assertEqual([d.primary_state for d in result.days], [g.facts.state for g in givens])
        for day in result.days:
            self.assertRegex(repr(day), r"^\W*StepsDay\W*$")


# ---- R11 ----


class R11CountsAndCompleteness(Checks):
    def test_counts_and_complete_are_range_summarys(self) -> None:
        for seed in range(6):
            with self.subTest(seed=seed):
                rng = random.Random(700 + seed)
                period = custom(D0, D0 + timedelta(days=44))
                givens = random_givens(rng, dates_from(D0, 45))
                returned = []

                def keep(real, kwargs):
                    returned.append(real(**kwargs))  # noqa: B023 - the closure runs within this loop iteration
                    return returned[-1]  # noqa: B023 - the closure runs within this loop iteration

                with summarize_replaced(keep):
                    result = compose_steps_range(period=period, days=[g.day() for g in givens])
                self.check_result(result, period, givens)
                self.assertIs(result.range_summary, returned[0])
        # Mixed processor versions are reported by the RangeSummary, unchanged.
        givens = [
            built(DaySpec(D0, steps=3, processor="interpret-steps@2", first_id=1)),
            derived("measured", D0 + timedelta(days=1)),
        ]
        result = self.composed(custom(D0, D0 + timedelta(days=1)), givens)
        self.assertEqual(
            result.range_summary.processor_versions, ("interpret-steps@1", "interpret-steps@2")
        )

    def test_total_does_not_change_completeness(self) -> None:
        period = custom(D0, D0 + timedelta(days=2))
        dates = dates_from(D0, 3)
        all_measured = [
            built(DaySpec(day, steps=10 * (k + 1), first_id=10 * k + 1))
            for k, day in enumerate(dates)
        ]
        conditioned = [
            built(
                DaySpec(
                    day,
                    "measured",
                    frozenset({"duplicate-grouped", "inferred-attribution"}),
                    steps=5,
                    first_id=10 * k + 1,
                )
            )
            for k, day in enumerate(dates)
        ]
        cases = [
            ("every date measured", all_measured, True),
            ("evidence conditions on measured dates", conditioned, True),
            ("derived and measured", [derived("measured", day) for day in dates], True),
            ("an absent date", all_measured[:2], False),
            (
                "a partial date",
                with_day(
                    all_measured, 1, built(DaySpec(dates[1], "partial", steps=5, first_id=11))
                ),
                False,
            ),
            (
                "a publication condition",
                with_day(all_measured, 2, all_measured[2].attached(["superseded"])),
                False,
            ),
            (
                "a missing date",
                with_day(all_measured, 0, built(DaySpec(dates[0], "missing"))),
                False,
            ),
            ("no days", [], False),
        ]
        for label, givens, complete in cases:
            with self.subTest(label):
                result = self.composed(period, givens)
                self.assertIs(result.range_summary.complete, complete)


# ---- R12 ----


class R12ResultValue(unittest.TestCase):
    def test_steps_range_fields_are_exact(self) -> None:
        for cls, names in ((StepsRange, RANGE_FIELDS), (StepsDay, DAY_FIELDS)):
            with self.subTest(cls.__name__):
                self.assertTrue(dataclasses.is_dataclass(cls))
                self.assertTrue(cls.__dataclass_params__.frozen)
                self.assertEqual([f.name for f in dataclasses.fields(cls)], names)
                for item in dataclasses.fields(cls):
                    self.assertIs(item.default, dataclasses.MISSING, item.name)
                    self.assertIs(item.default_factory, dataclasses.MISSING, item.name)
        # The operation takes exactly its two keyword-only arguments; any other call is a TypeError, not a failure.
        period, givens = base_range()
        days = [g.day() for g in givens]
        for label, call in (
            ("positional", lambda: cast(Any, compose_steps_range)(period, days)),
            ("positional period", lambda: cast(Any, compose_steps_range)(period, days=days)),
            ("no days", lambda: cast(Any, compose_steps_range)(period=period)),
            ("no period", lambda: cast(Any, compose_steps_range)(days=days)),
            ("nothing", lambda: cast(Any, compose_steps_range)()),
            (
                "another keyword",
                lambda: cast(Any, compose_steps_range)(period=period, days=days, today=D0),
            ),
        ):
            with self.subTest(call=label):
                with self.assertRaises(TypeError) as caught:
                    call()
                self.assertNotIsInstance(caught.exception, StepsRangeFailure)
        for name in RANGE_FIELDS:
            self.assertNotRegex(
                name, r"bytes|digest|sha256|watermark|primary_state|mean|average|rate"
            )
        # No public encoder or decoder is defined here. Names imported from elsewhere are not checked.
        defined = [
            name
            for name, value in vars(module).items()
            if not name.startswith("_") and getattr(value, "__module__", None) == module.__name__
        ]
        self.assertIn("compose_steps_range", defined)
        for name in defined:
            self.assertNotRegex(name.lower(), r"encode|decode|bytes|digest|sha256|json|serial")

    def test_reprs_carry_no_dates_or_health_values(self) -> None:
        period = custom(date(1987, 5, 6), MARKER_DATE)
        dates = dates_from(period.first_date, 31)
        states = (
            "measured",
            "partial",
            "measured",
            "missing",
            "measured",
            "unresolved",
            "measured",
            "partial",
            "failed",
            "measured",
            "measured",
            "measured",
        )
        picked = dates[::2][:11] + [MARKER_DATE]
        givens = [
            built(
                DaySpec(
                    day,
                    state,
                    frozenset({"duplicate-grouped"}) if state == "measured" else frozenset(),
                    ("refresh-failed",) if k % 2 else (),
                    steps=MARKER_STEPS,
                    first_id=MARKER_ID,
                    installation=MARKER_INSTALLATION,
                    processor=MARKER_PROCESSOR,
                )
            )
            for k, (day, state) in enumerate(zip(picked, states, strict=True))
        ]
        summary = range_summary_contract.summarize_range(
            measure="daily-steps",
            record_type="steps",
            period=period,
            days=[g.day() for g in givens],
        )
        entries = tuple(
            StepsDay(
                g.facts.local_date,
                g.facts.state,
                g.facts.conditions,
                tuple(g.publication),
                MARKER_STEPS if g.facts.state in VALUED else None,
            )
            for g in givens
        )
        value = StepsRange(V1, summary, entries, MARKER_STEPS * 9)
        valued = sum(1 for g in givens if g.facts.state in VALUED)
        self.assertEqual(
            (summary.date_count, len(entries), valued, len(summary.absent_dates)), (31, 12, 9, 19)
        )
        forbidden = list(MARKER_TEXTS) + [
            str(MARKER_STEPS * 9),
            "datetime",
            "RangeSummary",
            "RangePeriod",
            *STATE_NAMES,
            *EVIDENCE_NAMES,
            *PUBLICATION_NAMES,
        ]
        for text in (repr(value), str(value)):
            for marker in forbidden:
                self.assertNotIn(marker, text)
            self.assertTrue(text.startswith("StepsRange"), text)
            for shown in (V1, "daily-steps"):
                self.assertIn(shown, text)
            rest = text.replace(V1, "").replace("daily-steps", "")
            self.assertIn("steps", rest)
            self.assertEqual(re.findall(r"\d+", rest), ["31", "12", "9", "19"])
        for entry in entries + (
            StepsDay(MARKER_DATE, "partial", ("unallocatable-interval",), ("conflicted",), SAFE),
        ):
            for text in (repr(entry), str(entry)):
                self.assertRegex(text, r"^\W*StepsDay\W*$")
        for name in FAILURES:
            self.assertRegex(
                repr(StepsRangeFailure(name)), r"^StepsRangeFailure\W*" + re.escape(name) + r"\W*$"
            )
            self.assertEqual(str(StepsRangeFailure(name)), name)


# ---- R13 ----


class R13FailureBoundary(Checks):
    def caller_cases(self):
        """(label, exception type, payload) for exceptions raised by a caller's iterable."""
        out = []
        for payload_kind in ("dict", "text", "subclass"):
            marker = MARKER_TEXT.encode().decode()
            if payload_kind == "dict":
                payload = {"synthetic": marker, "date": MARKER_DATE}
            elif payload_kind == "text":
                payload = marker
            else:
                payload = NamedFailure(FAILURES[1])
                payload.marker = marker
            for label, failure_type in (
                ("StepsRangeFailure", StepsRangeFailure),
                ("_Refusal", forged_refusal),
                ("RangeSummaryFailure", lambda payload: range_refusal(args=(payload,))),
                ("ValueError", ValueError),
                ("TypeError", TypeError),
                ("StopIteration", StopIteration),
            ):
                out.append((f"{label} {payload_kind}", failure_type, payload))
        return out

    def recording_probe(self, phase: int) -> None:
        """Caller exceptions (phase 1) and summarize_range exceptions (phase 2) whose `__str__`, `__repr__`,
        `__getattribute__`, `__eq__`, `__hash__`, `args`, or `__class__` record their use: the unit uses none of them."""
        period, givens = base_range()
        days = [g.day() for g in givens]
        bases = (ValueError, StepsRangeFailure, module._Refusal, RangeSummaryFailure, CallerFailure)
        for base in bases:
            for hook in HOOKS:
                with self.subTest(base=base.__name__, hook=hook, phase=phase):
                    calls, armed = [], [False]
                    raised = recording_exception(
                        base, hook, calls, armed, MARKER_TEXT.encode().decode()
                    )
                    if phase == 1:
                        given, behaviour, expected = (
                            RaisingIterable(lambda payload: raised, MARKER_TEXT, "next"),  # noqa: B023 - the closure runs within this loop iteration
                            None,
                            INVALID,
                        )
                    else:
                        given, behaviour, expected = days, raising(lambda: raised), INVARIANT  # noqa: B023 - the closure runs within this loop iteration
                    forbidden = input_objects(period, given) | {id(raised)}
                    armed[0] = True
                    try:
                        failure = self.captured(period, given, behaviour)
                    finally:
                        armed[0] = False
                    self.assertIs(
                        cast(Any, given).raised if phase == 1 else cast(Any, behaviour).raised[-1],
                        raised,
                    )
                    self.assertEqual(calls, [], "the unit inspected the exception")
                    self.check_failure(failure, expected, forbidden)

    def test_caller_raised_failures_are_input_invalid_and_never_inspected(self) -> None:
        self.recording_probe(1)
        period, givens = base_range()
        for label, failure_type, payload in self.caller_cases():
            for stage in ("iter", "next"):
                with self.subTest(label, stage=stage):
                    built_raised = failure_type(payload)
                    days = RaisingIterable(
                        lambda given, built_raised=built_raised: built_raised, payload, stage
                    )
                    if failure_type is StopIteration and stage == "next":
                        # A StopIteration from __next__ ends the iteration: an empty range.
                        self.composed(period, [], days=days)
                        continue

                    def check():
                        with summarize_replaced() as calls:
                            failure = self.assert_safe_failure(
                                INVALID,
                                period,
                                days,  # noqa: B023 - the closure runs within this loop iteration
                                payloads=(payload,),  # noqa: B023 - the closure runs within this loop iteration
                            )
                        self.assertIsNot(failure.failure, payload)  # noqa: B023 - the closure runs within this loop iteration
                        self.assertEqual(calls, [])
                        self.assertIs(days.raised, built_raised)  # noqa: B023 - the closure runs within this loop iteration

                    self.in_contexts(check)

        # A generator that yields valid days and then raises.
        def generator():
            yield givens[0].day()
            raise ValueError(MARKER_TEXT, givens[1].day())

        self.assert_safe_failure(INVALID, period, generator())

    def test_forged_and_poisoned_refusals_are_input_invalid(self) -> None:
        period, _ = base_range()
        factories: list[tuple[str, Callable[[], BaseException]]] = []
        for base in (StepsRangeFailure, module._Refusal):
            for name in FAILURES:
                factories.append(
                    (
                        f"{base.__name__} {name}",
                        lambda base=base, name=name: (
                            forged_refusal(name.encode().decode())
                            if base is module._Refusal
                            else base(name.encode().decode())
                        ),
                    )
                )
            for attribute in ("args", "failure", "__str__"):

                def poison(base=base, attribute=attribute):
                    def explode(*args):
                        raise ValueError(MARKER_TEXT)

                    # Construct before poisoning: the public constructor assigns failure.
                    if base is module._Refusal:
                        subtype = private_subclass(base, "PoisonedFailure", {})
                        value = forged_refusal(FAILURES[1].encode().decode(), subtype)
                        try:
                            setattr(
                                subtype,
                                attribute,
                                explode if attribute == "__str__" else property(explode),
                            )
                        except Exception as error:
                            raise unittest.SkipTest(
                                f"cannot poison {base.__name__}: {type(error).__name__}"
                            ) from None
                        return value
                    subtype = type("PoisonedFailure", (base,), {})
                    value = subtype(FAILURES[1].encode().decode())
                    setattr(
                        subtype, attribute, explode if attribute == "__str__" else property(explode)
                    )
                    return value

                factories.append((f"poisoned {base.__name__} {attribute}", poison))
        for label, factory in factories:
            for stage in ("iter", "next"):
                with self.subTest(label, stage=stage):
                    raised = factory()
                    days = RaisingIterable(
                        lambda payload, raised=raised: raised, MARKER_TEXT, stage
                    )
                    self.in_contexts(
                        lambda: self.assert_safe_failure(INVALID, period, days, payloads=(raised,))  # noqa: B023 - the closure runs within this loop iteration
                    )
                    self.assertIs(days.raised, raised)

    def test_other_base_exceptions_and_groups_follow_their_phase(self) -> None:
        period, givens = base_range()
        days = [g.day() for g in givens]
        factories = (
            ("BaseException subclass", lambda: CallerFailure(MARKER_TEXT)),
            (
                "BaseExceptionGroup",
                lambda: BaseExceptionGroup(MARKER_TEXT, [CallerFailure(MARKER_TEXT)]),
            ),
            ("ExceptionGroup", lambda: ExceptionGroup(MARKER_TEXT, [ValueError(MARKER_TEXT)])),
            (
                "group holding KeyboardInterrupt",
                lambda: BaseExceptionGroup(MARKER_TEXT, [KeyboardInterrupt(MARKER_TEXT)]),
            ),
            (
                "group holding SystemExit",
                lambda: BaseExceptionGroup(MARKER_TEXT, [SystemExit(MARKER_TEXT)]),
            ),
        )
        for label, factory in factories:
            for stage in ("iter", "next"):
                with self.subTest(label, phase=1, stage=stage):
                    iterable = RaisingIterable(
                        lambda payload, factory=factory: factory(), MARKER_TEXT, stage
                    )
                    self.in_contexts(lambda: self.assert_safe_failure(INVALID, period, iterable))  # noqa: B023 - the closure runs within this loop iteration
            with self.subTest(label, phase=2):
                self.in_contexts(
                    lambda: self.assert_safe_failure(
                        INVARIANT,
                        period,
                        days,
                        behaviour=raising(factory),  # noqa: B023 - the closure runs within this loop iteration
                    )
                )
            with self.subTest(label, phase=2, code="own"):
                self.in_contexts(lambda: self.own_code_probe(factory))  # noqa: B023 - the closure runs within this loop iteration
        for label, factory in (
            ("ValueError", lambda: ValueError(MARKER_TEXT)),
            ("TypeError", lambda: TypeError(MARKER_TEXT)),
            ("StepsRangeFailure", lambda: StepsRangeFailure(FAILURES[1])),
        ):
            with self.subTest(label, phase=2, code="own"):
                self.in_contexts(lambda: self.own_code_probe(factory))  # noqa: B023 - the closure runs within this loop iteration

    def test_process_control_propagates(self) -> None:
        period, givens = base_range()
        days = [g.day() for g in givens]
        for control in (KeyboardInterrupt, SystemExit, GeneratorExit):
            for subtype in (control, type("CallerControl", (control,), {})):
                raised = subtype(MARKER_TEXT)
                callers = [
                    ("iter", RaisingIterable(lambda payload: raised, MARKER_TEXT, "iter"), None),  # noqa: B023 - the closure runs within this loop iteration
                    ("next", RaisingIterable(lambda payload: raised, MARKER_TEXT, "next"), None),  # noqa: B023 - the closure runs within this loop iteration
                    ("summarize_range", days, raising(lambda: raised)),  # noqa: B023 - the closure runs within this loop iteration
                ]
                for stage, given, behaviour in callers:
                    with self.subTest(control=subtype.__name__, stage=stage):

                        def check():
                            try:
                                if behaviour is None:  # noqa: B023 - the closure runs within this loop iteration
                                    compose_steps_range(period=period, days=given)  # noqa: B023 - the closure runs within this loop iteration
                                else:
                                    with summarize_replaced(behaviour):  # noqa: B023 - the closure runs within this loop iteration
                                        compose_steps_range(period=period, days=given)  # noqa: B023 - the closure runs within this loop iteration
                            except subtype as failure:  # noqa: B023 - the closure runs within this loop iteration
                                self.assertIs(failure, raised)  # noqa: B023 - the closure runs within this loop iteration
                            else:
                                self.fail("process control was swallowed")

                        check()
                        try:
                            raise ValueError(MARKER_TEXT)
                        except ValueError:
                            check()
                with self.subTest(control=subtype.__name__, stage="own code"):
                    self.in_contexts(
                        lambda: self.own_code_probe(lambda: subtype(MARKER_TEXT), control=True)  # noqa: B023 - the closure runs within this loop iteration
                    )

    def test_subclasses_are_refused_before_their_hooks_run(self) -> None:
        period, givens = base_range()
        measured = givens[0]
        summary, header = measured.summary, measured.summary.header
        position = header.watermark.positions[0]
        missing = givens[1].day()

        def placements(make):
            def days(given_summary=summary, conditions=("conflicted",)):
                return [RangeDay(given_summary, conditions), missing]

            def in_header(**changes):
                return days(
                    dataclasses.replace(summary, header=dataclasses.replace(header, **changes))
                )

            def in_watermark(**changes):
                return in_header(watermark=dataclasses.replace(header.watermark, **changes))

            def in_position(**changes):
                return in_watermark(positions=(dataclasses.replace(position, **changes),))

            out = [
                (
                    "period kind",
                    RangePeriod(make(str, "custom"), period.first_date, period.last_date),
                    days(),
                ),
                (
                    "period first date",
                    RangePeriod("custom", make(date, period.first_date), period.last_date),
                    days(),
                ),
                (
                    "period last date",
                    RangePeriod("custom", period.first_date, make(date, period.last_date)),
                    days(),
                ),
                ("publication condition", period, days(conditions=[make(str, "conflicted")])),
                ("publication collection", period, days(conditions=make(tuple, ("conflicted",)))),
                (
                    "fallback identities",
                    period,
                    in_header(fallback_timezone_identities=make(tuple, (FALLBACK,))),
                ),
                (
                    "fallback identity",
                    period,
                    in_header(fallback_timezone_identities=(make(str, FALLBACK),)),
                ),
                (
                    "evidence conditions",
                    period,
                    in_header(evidence_conditions=make(tuple, header.evidence_conditions)),
                ),
                (
                    "evidence condition",
                    period,
                    in_header(evidence_conditions=(make(str, "duplicate-grouped"),)),
                ),
                ("local date", period, in_header(local_date=make(date, header.local_date))),
                ("selection policy", period, in_header(source_selection_policy=make(int, 7))),
                (
                    "positions",
                    period,
                    in_watermark(positions=make(tuple, header.watermark.positions)),
                ),
                (
                    "evidence digest",
                    period,
                    in_watermark(
                        evidence_set_sha256=make(str, header.watermark.evidence_set_sha256)
                    ),
                ),
                (
                    "installation",
                    period,
                    in_position(installation_id=make(str, position.installation_id)),
                ),
                ("sequence", period, in_position(sequence=make(int, position.sequence))),
                (
                    "receipt time",
                    period,
                    in_position(receipt_time=make(datetime, position.receipt_time)),
                ),
                (
                    "processing time",
                    period,
                    in_position(processed_at=make(datetime, position.processed_at)),
                ),
            ]
            for name in ("header_bytes", "evidence_bytes", "body_bytes"):
                out.append(
                    (
                        name,
                        period,
                        days(
                            dataclasses.replace(
                                summary, **{name: make(bytes, getattr(summary, name))}
                            )
                        ),
                    )
                )
            out.append(
                (
                    "summary digest",
                    period,
                    days(
                        dataclasses.replace(
                            summary, summary_sha256=make(str, summary.summary_sha256)
                        )
                    ),
                )
            )
            for name in (
                "contract_version",
                "derivation_version",
                "measure",
                "record_type",
                "processor_version",
                "primary_state",
                "body_sha256",
            ):
                out.append((name, period, in_header(**{name: make(str, getattr(header, name))})))
            for name in COVERAGE_FIELDS:
                counts = {field: getattr(header.coverage, field) for field in COVERAGE_FIELDS}
                out.append(
                    (
                        f"coverage {name}",
                        period,
                        in_header(coverage=Coverage(**{**counts, name: make(int, counts[name])})),
                    )
                )
            return out

        count = 0
        for hook in ("__eq__", "__hash__", "__len__", "__bool__", "__lt__"):
            for raised in (ValueError, CallerFailure):
                calls = []
                hostiles = []

                def make(base, value, hook=hook, raised=raised, calls=calls, hostiles=hostiles):
                    hostiles.append(hostile_value(base, value, hook, calls, raised))
                    return hostiles[-1]

                for label, bad_period, days in placements(make):
                    count += 1
                    with self.subTest(label, hook=hook, raised=raised.__name__):
                        with summarize_replaced() as range_calls:
                            self.assert_safe_failure(
                                INVALID,
                                bad_period,
                                days,
                                payloads=tuple(hostiles),
                                hook_calls=calls,
                            )
                        self.assertEqual(range_calls, [])
        self.assertEqual(count, 5 * 2 * 34)
        # Records whose attribute reads run caller code.
        calls = []
        records = {
            cls: hostile_record(cls, calls)
            for cls in (
                RangePeriod,
                RangeDay,
                HealthSummary,
                SummaryHeader,
                Coverage,
                DataWatermark,
                DeliveryPosition,
            )
        }
        cases = [
            ("period", records[RangePeriod], [missing]),
            ("day", period, [records[RangeDay], missing]),
            ("summary", period, [RangeDay(records[HealthSummary], ()), missing]),
            (
                "header",
                period,
                [
                    RangeDay(dataclasses.replace(summary, header=records[SummaryHeader]), ()),
                    missing,
                ],
            ),
            (
                "coverage",
                period,
                [
                    RangeDay(
                        dataclasses.replace(
                            summary, header=dataclasses.replace(header, coverage=records[Coverage])
                        ),
                        (),
                    ),
                    missing,
                ],
            ),
            (
                "watermark",
                period,
                [
                    RangeDay(
                        dataclasses.replace(
                            summary,
                            header=dataclasses.replace(header, watermark=records[DataWatermark]),
                        ),
                        (),
                    ),
                    missing,
                ],
            ),
            (
                "position",
                period,
                [
                    RangeDay(
                        dataclasses.replace(
                            summary,
                            header=dataclasses.replace(
                                header,
                                watermark=dataclasses.replace(
                                    header.watermark, positions=(records[DeliveryPosition],)
                                ),
                            ),
                        ),
                        (),
                    ),
                    missing,
                ],
            ),
        ]
        for label, bad_period, days in cases:
            with self.subTest(record=label):

                def check():
                    with summarize_replaced() as range_calls:
                        self.assert_safe_failure(
                            INVALID,
                            bad_period,  # noqa: B023 - the closure runs within this loop iteration
                            days,  # noqa: B023 - the closure runs within this loop iteration
                            payloads=tuple(records.values()),
                            hook_calls=calls,
                        )
                    self.assertEqual(range_calls, [])

                self.in_contexts(check)

    def test_internal_refusals_keep_their_module_constants(self) -> None:
        period, givens = base_range()
        cases = [
            (
                INVALID,
                [g.day() for g in with_day(givens, 0, rebodied(givens[0], b'{"steps": 4321}'))],
                None,
            ),
            (
                INVALID,
                [g.day() for g in with_day(givens, 0, rebodied(givens[0], steps_body(0)))],
                None,
            ),
            (
                INVALID,
                [g.day() for g in with_day(givens, 1, rebodied(givens[1], steps_body(3)))],
                None,
            ),
            (
                UNSUPPORTED,
                [
                    g.day()
                    for g in with_day(
                        givens, 1, with_header(givens[1], derivation_version="derive-daily-steps@2")
                    )
                ],
                None,
            ),
            (INVARIANT, [g.day() for g in givens], raising(lambda: ValueError(MARKER_TEXT))),
            (INVARIANT, [g.day() for g in givens], returning(lambda result: None)),
        ]
        for index, (expected, days, behaviour) in enumerate(cases):
            with self.subTest(expected, case=index):
                self.in_contexts(
                    lambda: self.assert_safe_failure(expected, period, days, behaviour=behaviour)  # noqa: B023 - the closure runs within this loop iteration
                )

    def test_upstream_misbehaviour_is_invariant_violated(self) -> None:
        self.recording_probe(2)
        period, givens = base_range()
        days = [g.day() for g in givens]
        subclass = type("CallerRangeFailure", (RangeSummaryFailure,), {})
        summary_subclass = type("CallerRangeSummary", (RangeSummary,), {})
        raised: list[tuple[str, Callable[[], BaseException]]] = [
            ("subclass with a valid name", lambda: subclass("range-input-invalid")),
            ("subclass with another name", lambda: subclass("range-period-invalid")),
            ("ValueError", lambda: ValueError(MARKER_TEXT)),
            ("KeyError", lambda: KeyError(MARKER_TEXT)),
            ("TypeError", lambda: TypeError(MARKER_TEXT)),
            (
                "SummaryContractFailure",
                lambda: summary_contract.SummaryContractFailure("summary-input-invalid"),
            ),
        ]
        for name in FAILURES:
            raised.append((f"StepsRangeFailure {name}", lambda name=name: StepsRangeFailure(name)))
            raised.append((f"_Refusal {name}", lambda name=name: forged_refusal(name)))
        returned = [
            ("None", lambda result: None),
            (
                "a dict",
                lambda result: {
                    f.name: getattr(result, f.name) for f in dataclasses.fields(result)
                },
            ),
            ("a tuple", lambda result: dataclasses.astuple(result)),
            (
                "a subclass",
                lambda result: summary_subclass(
                    *(getattr(result, f.name) for f in dataclasses.fields(result))
                ),
            ),
            (
                "a namespace",
                lambda result: types.SimpleNamespace(
                    **{f.name: getattr(result, f.name) for f in dataclasses.fields(result)}
                ),
            ),
        ]
        for label, factory in raised:
            with self.subTest(raised=label):
                payload = factory()
                behaviour = raising(lambda: payload)  # noqa: B023 - the closure runs within this loop iteration
                failure = self.assert_safe_failure(
                    INVARIANT, period, days, behaviour=behaviour, payloads=(payload,)
                )
                self.assertIs(behaviour.raised[-1], payload)
                self.assertIsNot(failure, payload)
        for label, factory in returned:
            with self.subTest(returned=label):
                self.in_contexts(
                    lambda: self.assert_safe_failure(
                        INVARIANT,
                        period,
                        days,
                        behaviour=returning(factory),  # noqa: B023 - the closure runs within this loop iteration
                    )
                )

    def test_failures_follow_the_shared_precedence(self) -> None:
        period = custom(D0, D0 + timedelta(days=5))
        dates = dates_from(D0, 6)
        first = built(DaySpec(dates[1], steps=10, first_id=1))
        second = built(DaySpec(dates[3], steps=20, first_id=11))
        stranger = built(
            DaySpec(dates[4], "missing", derivation="derive-daily-steps@2", first_id=21)
        )
        valued_stranger = built(
            DaySpec(dates[4], steps=30, derivation="derive-daily-steps@2", first_id=21)
        )
        malformed = rebodied(built(DaySpec(dates[0], steps=5, first_id=31)), b'{"steps":05}')
        late_malformed = rebodied(built(DaySpec(dates[5], steps=5, first_id=41)), b'{"steps":5.0}')
        type_fault = with_header(first, local_date=datetime(2026, 1, 11))
        # A phase-1 fault comes first, before summarize_range is called.
        self.refused_before_range_checks(
            INVALID, period, [second.day(), type_fault.day(), stranger.day(), late_malformed.day()]
        )
        self.refused_before_range_checks(
            INVALID,
            period,
            [malformed.day(), stranger.day(), RangeDay(second.summary, "conflicted")],
        )
        self.refused_before_range_checks(INVALID, datetime(2026, 1, 10), [stranger.day()])
        # A range fault comes before an unsupported version.
        for days in (
            [second.day(), first.day(), stranger.day()],
            [stranger.day(), first.day()],
            [
                first.day(),
                stranger.day(),
                built(DaySpec(dates[5] + timedelta(days=1), steps=3)).day(),
            ],
            [first.day(), stranger.attached(["stale"]).day()],
        ):
            with summarize_replaced() as calls:
                self.refused(INVALID, period, days)
            self.assertEqual(len(calls), 1)
        # An unsupported version comes before a body fault, on any date.
        for days in (
            [malformed.day(), stranger.day()],
            [malformed.day(), first.day(), valued_stranger.day()],
            [first.day(), stranger.day(), late_malformed.day()],
            [malformed.day(), second.day(), stranger.day(), late_malformed.day()],
        ):
            self.refused(UNSUPPORTED, period, days)
        # A body fault without other faults.
        self.refused(INVALID, period, [malformed.day(), first.day()])
        self.refused(INVALID, period, [first.day(), late_malformed.day()])


# ---- R14 ----


def marker_failure_cases() -> list[tuple[str, str, RangePeriod, object, object]]:
    """Each failure among marker days: (label, expected failure, period, days, stand-in behaviour)."""
    period = custom(date(1987, 5, 6), MARKER_DATE)

    def marker(day: date = MARKER_DATE, state: str = "measured", **changes) -> Given:
        return built(
            DaySpec(
                day,
                state,
                steps=MARKER_STEPS,
                first_id=MARKER_ID,
                installation=MARKER_INSTALLATION,
                processor=MARKER_PROCESSOR,
                **changes,
            )
        )

    day = marker().attached(["refresh-failed"])
    earlier = marker(date(1987, 6, 1))
    days = [earlier.day(), day.day()]
    big = b'{"steps":' + str(MARKER_STEPS).encode() * 700 + b"}"
    return [
        (
            "spaced body",
            INVALID,
            period,
            [earlier.day(), rebodied(day, b'{"steps": %d}' % MARKER_STEPS).day()],
            None,
        ),
        (
            "body of another day",
            INVALID,
            period,
            [earlier.day(), rebodied(day, steps_body(MARKER_STEPS + 1), digest=False).day()],
            None,
        ),
        ("zero body", INVALID, period, [rebodied(earlier, steps_body(0)).day(), day.day()], None),
        (
            "body above the bound",
            INVALID,
            period,
            [earlier.day(), rebodied(day, steps_body(SAFE + 1)).day()],
            None,
        ),
        ("long body", INVALID, period, [earlier.day(), rebodied(day, big).day()], None),
        (
            "body on a day without a value",
            INVALID,
            period,
            [
                rebodied(marker(date(1987, 6, 1), "missing"), steps_body(MARKER_STEPS)).day(),
                day.day(),
            ],
            None,
        ),
        (
            "unsupported derivation",
            UNSUPPORTED,
            period,
            [earlier.day(), marker(derivation=MARKER_DERIVATION).day()],
            None,
        ),
        ("out of order", INVALID, period, [day.day(), earlier.day()], None),
        ("repeated", INVALID, period, [day.day(), day.day()], None),
        ("outside the period", INVALID, custom(date(1987, 5, 6), date(1987, 6, 4)), days, None),
        (
            "heart rate",
            INVALID,
            period,
            [marker(measure="heart-rate-summary", record_type="heart-rate").day()],
            None,
        ),
        (
            "unknown publication condition",
            INVALID,
            period,
            [RangeDay(day.summary, [MARKER_TEXT])],
            None,
        ),
        (
            "conditions generator",
            INVALID,
            period,
            [RangeDay(day.summary, (n for n in [MARKER_TEXT]))],
            None,
        ),
        (
            "period datetime",
            INVALID,
            RangePeriod("custom", date(1987, 5, 6), datetime(1987, 6, 5, 3, 4)),
            days,
            None,
        ),
        (
            "naive receipt time",
            INVALID,
            period,
            [
                with_header(
                    day,
                    watermark=dataclasses.replace(
                        day.summary.header.watermark,
                        positions=(
                            dataclasses.replace(
                                day.summary.header.watermark.positions[0],
                                receipt_time=datetime(1987, 6, 5, 3, 4),
                            ),
                        ),
                    ),
                ).day()
            ],
            None,
        ),
        (
            "mapping days",
            INVALID,
            period,
            {RangeDay(day.summary, ("refresh-failed",)): MARKER_TEXT},
            None,
        ),
        ("number days", INVALID, period, MARKER_STEPS * 3, None),
        (
            "raising days",
            INVALID,
            period,
            RaisingIterable(ValueError, (MARKER_TEXT, day), "next"),
            None,
        ),
        (
            "upstream ValueError",
            INVARIANT,
            period,
            days,
            raising(lambda: ValueError(MARKER_TEXT, MARKER_DATE)),
        ),
        (
            "upstream result",
            INVARIANT,
            period,
            days,
            returning(lambda result: (MARKER_TEXT, result)),
        ),
        (
            "upstream refusal",
            INVALID,
            period,
            days,
            raising(lambda: range_refusal(args=(MARKER_TEXT,))),
        ),
        (
            "upstream subclass",
            INVARIANT,
            period,
            days,
            raising(
                lambda: type("CallerRangeFailure", (RangeSummaryFailure,), {})(
                    "range-input-invalid"
                )
            ),
        ),
    ]


class R14HealthDataFree(Checks):
    def test_failures_carry_only_their_name(self) -> None:
        cases = marker_failure_cases()
        self.assertEqual({expected for _, expected, _, _, _ in cases}, set(FAILURES))
        for label, expected, period, days, behaviour in cases:
            with self.subTest(label):
                first = self.captured(period, days, behaviour)
                second = self.captured(period, days, behaviour)
                for failure in (first, second):
                    self.assertIs(type(failure), StepsRangeFailure)
                    self.assertEqual(failure.args, (expected,))
                    self.assertIs(failure.failure, FAILURES[FAILURES.index(expected)])
                    self.assertIs(failure.args[0], failure.failure)
                    self.assertEqual(vars(failure), {"failure": failure.failure})
                    self.assertEqual(str(failure), expected)
                    for text in (
                        str(failure),
                        repr(failure),
                        repr(failure.args),
                        repr(vars(failure)),
                        "".join(traceback.format_exception_only(failure)),
                    ):
                        self.assertTrue(marker_free(text), text)
                # Each failure is a fresh object.
                self.assertIsNot(first, second)

    def test_failure_traceback_holds_no_input(self) -> None:
        for label, expected, period, days, behaviour in marker_failure_cases():
            for context in ("none", "ValueError", "JSONDecodeError", "RangeSummaryFailure"):
                with self.subTest(label, context=context):

                    def check():
                        self.assert_safe_failure(expected, period, days, behaviour=behaviour)  # noqa: B023 - the closure runs within this loop iteration

                    if context == "none":
                        check()
                    elif context == "ValueError":
                        try:
                            raise ValueError(MARKER_TEXT, MARKER_DATE)
                        except ValueError:
                            check()
                    elif context == "JSONDecodeError":
                        try:
                            json.loads('{"steps":"' + MARKER_TEXT + '",}')
                        except json.JSONDecodeError as caller_error:
                            self.assertIn(MARKER_TEXT, caller_error.doc)
                            check()
                    else:
                        try:
                            raise RangeSummaryFailure("range-input-invalid")
                        except RangeSummaryFailure:
                            check()

    def test_caller_exceptions_are_never_chained(self) -> None:
        for label, expected, period, days, behaviour in marker_failure_cases():
            with self.subTest(label):
                self.in_contexts(
                    lambda: self.assert_safe_failure(expected, period, days, behaviour=behaviour)  # noqa: B023 - the closure runs within this loop iteration
                )
                # Inside a handler for a chained exception group as well.
                try:
                    try:
                        raise KeyError(MARKER_TEXT)
                    except KeyError as cause:
                        raise ExceptionGroup(MARKER_TEXT, [ValueError(MARKER_TEXT)]) from cause
                except ExceptionGroup:
                    failure = self.captured(period, days, behaviour)
                self.assertIsNone(failure.__cause__)
                self.assertIsNone(failure.__context__)


if __name__ == "__main__":
    unittest.main()
