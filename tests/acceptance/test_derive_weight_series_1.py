"""Acceptance tests for `derive-weight-series@1`.

Requirement numbers refer to `packs/derive-weight-series-1.spec.md`. Every Weight record is synthetic. Its projection
is built here, or taken from the `projection/v1` positive vectors, and turned into Canonical Revision bytes by the
published `interpret_source_projection.interpret` with `interpret_weight.PROCESSOR`, so the revision layout is the
processor's own. Expected summaries come from a short model of R6-R12 written in this file, from the records' facts,
and are encoded by this file's own RFC 8785 writer, never by the unit. Marker origins, instants, masses, dates, and
identities prove that failures, tracebacks, and reprs carry no input.
"""

from __future__ import annotations

import collections
import collections.abc
import contextlib
import dataclasses
import functools
import hashlib
import itertools
import json
import math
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
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import tzdata

from activity_tracker_portal import duplicate_observation_contract, summary_contract
from activity_tracker_portal.derive_weight_series import (
    DERIVATION_VERSION,
    FAILURES,
    MEASURE,
    PROCESSOR_VERSION,
    RECORD_TYPE,
    WINDOW_DAYS,
    RevisionBytes,
    SelectionPolicy,
    WeightEvidence,
    WeightOutcome,
    WeightPoint,
    WeightSeriesBody,
    WeightSeriesFailure,
    WeightTie,
    decode_weight_series_body,
    derive_weight_series,
    evidence_window,
)
from activity_tracker_portal.duplicate_observation_contract import Observation
from activity_tracker_portal.interpret_source_projection import (
    CanonicalRevision,
    FallbackTimezonePolicy,
    ProcessingInput,
    interpret,
)
from activity_tracker_portal.interpret_weight import PROCESSOR
from activity_tracker_portal.summary_contract import DeliveryPosition, HealthSummary

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
CONTRACT = json.loads((ROOT / "governance/scopes/derive-weight-series.1.json").read_text(encoding="utf-8"))
EFFECTS = json.loads((ROOT / "packs/derive-weight-series-1.effects.json").read_text(encoding="utf-8"))
SCOPE_MAP = (ROOT / "docs/governance/scope-map.md").read_text(encoding="utf-8")
VECTORS = {vector["name"]: vector
           for vector in json.loads((ROOT / "projection/v1/vectors/positive.json").read_text(encoding="utf-8"))["vectors"]
           if vector["record_type"] == "weight"}

V1 = "derive-weight-series@1"
PV = "interpret-weight@1"
INVALID = "weight-series-input-invalid"
UNSUPPORTED = "weight-series-processor-unsupported"
PENDING = "weight-series-evidence-pending"
INVARIANT = "weight-series-invariant-violated"

HC = "health-connect"
# Another source-system kind. Its records share origin strings with Health Connect ones but are other origins.
OTHER_KIND = "synthetic-kind"
ORIGIN_A = "org.synthetic.scale"
ORIGIN_B = "org.synthetic.phone"
ORIGIN_C = "org.synthetic.watch"
VECTOR_ORIGIN = "org.example.synthetic.source"
UTC = timezone.utc
D = date(2026, 1, 15)
LMT_TEXT = "2026-01-15T09:00:00Z"
LMT = datetime(2026, 1, 15, 9, tzinfo=UTC)
UTC_POLICY = FallbackTimezonePolicy("policy-utc", None, "UTC")
# The policy identity interpret-source-projection@1 gives a revision attributed by UTC_POLICY.
FALLBACK = "fallback-timezone:" + json.dumps([["policy-utc"], tzdata.IANA_VERSION], separators=(",", ":"))
POSITIONS = (DeliveryPosition("installation-a", 41, datetime(2026, 1, 17, 22, tzinfo=UTC),
                              datetime(2026, 1, 17, 22, 0, 3, tzinfo=UTC)),)
SLOT = '"@@mass@@"'

# Markers: no failure, traceback, or repr may show them.
MARKER_DAY = date(2031, 7, 29)
MARKER_ORIGIN = "org.synthetic.marker-origin"
MARKER_INSTANT = "2031-07-29T07:15:31.415926535Z"
MARKER_LATER = "2031-07-29T07:15:32.415926535Z"
MARKER_GRAMS = "73141.59265"
MARKER_OTHER_GRAMS = "73141.59266"
MARKER_RECORD = 8_314_159_265
MARKER_INSTALLATION = "installation-marker-27182"


# ---- Time and number oracles ----

INSTANT_TEXT = re.compile(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d{3}|\d{6}|\d{9}))?Z")
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def epoch_ns(text: str) -> int:
    year, month, day, hour, minute, second, fraction = INSTANT_TEXT.fullmatch(text).groups()
    whole = datetime(int(year), int(month), int(day), int(hour), int(minute), int(second), tzinfo=UTC)
    return (whole - EPOCH) // timedelta(seconds=1) * 10**9 + int((fraction or "").ljust(9, "0"))


def text9(ns: int) -> str:
    """The body's instant form: UTC, nine fraction digits, fixed width."""
    seconds, fraction = divmod(ns, 10**9)
    moment = datetime(1970, 1, 1) + timedelta(seconds=seconds)
    return (f"{moment.year:04d}-{moment.month:02d}-{moment.day:02d}T{moment.hour:02d}:{moment.minute:02d}:"
            f"{moment.second:02d}.{fraction:09d}Z")


def offset_seconds(offset: str) -> int:
    sign = -1 if offset[0] == "-" else 1
    return sign * (int(offset[1:3]) * 3600 + int(offset[4:6]) * 60)


def local_date_of(text: str, offset: str | None) -> date:
    """The local date interpret-source-projection@1 attributes: the offset, or the UTC fallback policy."""
    year, month, day, hour, minute, second, _ = INSTANT_TEXT.fullmatch(text).groups()
    moment = datetime(int(year), int(month), int(day), int(hour), int(minute), int(second))
    return (moment + timedelta(seconds=offset_seconds(offset or "+00:00"))).date()


def es_number(value) -> str:
    """ECMAScript Number::toString (RFC 8785) of a binary64 value."""
    value = float(value)
    if value == 0:
        return "0"
    if value < 0:
        return "-" + es_number(-value)
    _, digit_tuple, exponent = Decimal(repr(value)).as_tuple()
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


def canonical(value) -> str:
    """This suite's own RFC 8785 writer, for the values summaries and bodies hold."""
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if type(value) is int:
        return str(value)
    if type(value) is float:
        return es_number(value)
    if type(value) is str:
        return json.dumps(value, ensure_ascii=False)
    if type(value) in (list, tuple):
        return "[" + ",".join(canonical(item) for item in value) + "]"
    if type(value) is dict:
        keys = sorted(value, key=lambda key: key.encode("utf-16-be"))
        return "{" + ",".join(canonical(key) + ":" + canonical(value[key]) for key in keys) + "}"
    raise TypeError(type(value))


def encoded(value) -> bytes:
    return canonical(value).encode("utf-8")


def bits(value: float) -> bytes:
    return struct.pack(">d", value)


def window_of(day: date) -> tuple[date, date]:
    return (date.fromordinal(max(1, day.toordinal() - 2)),
            date.fromordinal(min(date.max.toordinal(), day.toordinal() + 2)))


# ---- Synthetic records and their revisions ----

@functools.lru_cache(maxsize=None)
def revision(record_id: int, selection_id: int, origin: str, instant: str, offset: str | None, grams: str,
             vector: str | None = None) -> tuple[bytes, bytes, str]:
    """Canonical Revision header bytes, body bytes, and policy identity, from the published processor."""
    if vector is not None:
        data = VECTORS[vector]["bytes"].encode("utf-8")
        parsed = json.loads(data)
        identity = parsed["metadata"]["id"]
        origin = parsed["metadata"]["data_origin"]["package_name"]
        offset = parsed["record"].get("zone_offset")
    else:
        identity = f"synthetic-source-{record_id}"
        record = {"time": instant}
        if offset is not None:
            record["zone_offset"] = offset
        record["weight_grams"] = SLOT[1:-1]
        projection = {
            "record_type": "weight",
            "projection_schema_version": 1,
            "projection_implementation_version": "0.1.0-synthetic",
            "sdk_version": "androidx.health.connect:connect-client:1.1.0",
            "provider_version": "synthetic-provider-1",
            "metadata": {"id": identity, "data_origin": {"package_name": origin}, "last_modified_time": LMT_TEXT,
                         "client_record_version": "0", "recording_method": 0},
            "record": record,
        }
        text = json.dumps(projection, ensure_ascii=False, separators=(",", ":"))
        data = text.replace(SLOT, grams).encode("utf-8")
    result = interpret(
        ProcessingInput(HC, origin, "weight", identity, record_id, selection_id, record_id + 7, sha(data), LMT, 1,
                        data),
        PROCESSOR, [UTC_POLICY] if offset is None else [])
    assert type(result) is CanonicalRevision, result
    return result.header_bytes, result.body_bytes, result.policy_identity


def edited(data: bytes, change) -> bytes:
    """JSON bytes with `change` applied to the parsed object, re-encoded canonically."""
    value = json.loads(data)
    change(value)
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


# Statuses: "usable" (a current revision and no failed job), "conflict", "conflict-failed", "failed" (no outcome),
# "failed-revision" and "failed-quarantine" (a failed job after that outcome), "quarantine", "policy-pending",
# "unmodeled", and "pending" (a newer projection with no outcome and no failed job).
NEWER_SELECTION = {"conflict", "conflict-failed", "pending", "failed"}
OUTCOME_KIND = {"quarantine": "quarantine", "failed-quarantine": "quarantine", "policy-pending": "policy-pending",
                "unmodeled": "unmodeled"}


@dataclasses.dataclass(frozen=True)
class Rec:
    """A synthetic Weight record, as the suite knows it."""

    record_id: int
    instant: str = "2026-01-15T07:15:00Z"
    grams: str = "72500.5"
    origin: str = ORIGIN_A
    offset: str | None = "+00:00"
    status: str = "usable"
    newer_selection: bool = False
    outcome_identity: str = "none"
    placed_on: date | None = None
    vector: str | None = None
    kind: str = HC

    @property
    def pair(self) -> tuple[str, str]:
        """The record's origin: its source-system kind and origin together."""
        return (self.kind, self.origin)

    @property
    def ns(self) -> int:
        return epoch_ns(self.instant)

    @property
    def mass(self) -> float:
        return float(json.loads(self.grams))

    @property
    def date(self) -> date:
        return self.placed_on or local_date_of(self.instant, self.offset)

    @property
    def usable(self) -> bool:
        return self.status == "usable"

    def selections(self) -> tuple[int, int]:
        """The current selection and the last revision's selection."""
        last = self.record_id * 100 + 3
        newer = self.status not in ("usable", "failed-revision") and (
            self.newer_selection or self.status in NEWER_SELECTION)
        return (last + 1 if newer else last), last


def vector_rec(name: str, record_id: int, **kw) -> Rec:
    record = VECTORS[name]["projection"]["record"]
    return Rec(record_id, record["time"], json.dumps(record["weight_grams"]), VECTOR_ORIGIN, record.get("zone_offset"),
               vector=name, **kw)


def revision_of(rec: Rec) -> tuple[bytes, bytes, str]:
    _, last = rec.selections()
    header, body, identity = revision(rec.record_id, last, rec.origin, rec.instant, rec.offset, rec.grams, rec.vector)
    if rec.placed_on is not None:
        def place(value):
            value["time"]["start"]["local_date"] = rec.placed_on.isoformat()
        header = edited(header, place)
    if rec.kind != HC:
        # The published processor writes only Health Connect revisions; the header names the record's own kind.
        header = edited(header, lambda value: value.__setitem__("source_system_kind", rec.kind))
    return header, body, identity


def evidence_of(rec: Rec) -> WeightEvidence:
    current, _ = rec.selections()
    header, body, identity = revision_of(rec)
    last_revision = WeightOutcome(rec.record_id * 100 + 1, "revision", PV, identity, RevisionBytes(header, body))
    if rec.status in ("usable", "failed-revision"):
        outcome = last_revision
    elif rec.status in OUTCOME_KIND:
        outcome = WeightOutcome(rec.record_id * 100 + 2, OUTCOME_KIND[rec.status], PV, rec.outcome_identity, None)
    else:
        outcome = None
    return WeightEvidence(
        rec.record_id, rec.kind, rec.origin, current, "conflict" if rec.status.startswith("conflict") else "projection",
        outcome, rec.status.startswith("failed") or rec.status == "conflict-failed", last_revision)


def evidence(recs) -> list[WeightEvidence]:
    return [evidence_of(rec) for rec in recs]


def policy(policy_id: int, first: date | None, last: date | None, *origins: str) -> SelectionPolicy:
    return SelectionPolicy(policy_id, first, last, tuple((HC, origin) for origin in origins))


def with_revision_bytes(item: WeightEvidence, header: bytes | None = None, body: bytes | None = None,
                        *, outcome_too: bool = True) -> WeightEvidence:
    """The item with its last revision's bytes replaced, and its current revision's too when it is the same one."""
    old = item.last_revision.revision
    new = RevisionBytes(old.header_bytes if header is None else header, old.body_bytes if body is None else body)
    last_revision = dataclasses.replace(item.last_revision, revision=new)
    outcome = item.outcome
    if outcome_too and outcome is not None and outcome == item.last_revision:
        outcome = last_revision
    return dataclasses.replace(item, outcome=outcome, last_revision=last_revision)


def header_edit(item: WeightEvidence, change, **kw) -> WeightEvidence:
    return with_revision_bytes(item, header=edited(item.last_revision.revision.header_bytes, change), **kw)


def body_edit(item: WeightEvidence, body: bytes) -> WeightEvidence:
    """A new body, with the header's body digest updated, so only the body's shape is wrong."""
    header = edited(item.last_revision.revision.header_bytes, lambda value: value.__setitem__("body_sha256", sha(body)))
    return with_revision_bytes(item, header=header, body=body)


# ---- Independent model of R5-R12 ----

STANDINGS = ("contributing", "unresolved", "in-conflict", "policy-pending", "failed", "quarantined")


@dataclasses.dataclass
class Expected:
    failure: str | None = None
    entries: tuple = ()
    reported: frozenset = frozenset()
    policy: int | None = None
    state: str | None = None
    conditions: tuple = ()
    body: WeightSeriesBody | None = None
    header_bytes: bytes = b""
    evidence_bytes: bytes = b""
    body_bytes: bytes | None = None
    eligible: tuple = ()
    grouped_across_dates: bool = False


def applies(item: SelectionPolicy, day: date) -> bool:
    return (item.first_date is None or item.first_date <= day) and (item.last_date is None or day <= item.last_date)


def position_json(position: DeliveryPosition) -> dict:
    def text(value: datetime) -> str:
        value = value.astimezone(UTC)
        return (f"{value.year:04d}-{value.month:02d}-{value.day:02d}T{value.hour:02d}:{value.minute:02d}:"
                f"{value.second:02d}.{value.microsecond:06d}Z")

    return {"installation_id": position.installation_id, "sequence": str(position.sequence),
            "receipt_time": text(position.receipt_time), "processed_at": text(position.processed_at)}


def point_json(point: WeightPoint) -> dict:
    return {"instant": text9(point.instant_ns), "record_ids": [str(r) for r in point.record_ids],
            "weight_grams": point.weight_grams}


def body_json(body: WeightSeriesBody) -> dict:
    return {
        "latest": None if body.latest is None else point_json(body.latest),
        "points": [point_json(point) for point in body.points],
        "ties": [{"instant": text9(tie.instant_ns), "record_ids": [str(r) for r in tie.record_ids]} for tie in body.ties],
    }


def model(recs, policies=(), day: date = D, positions=POSITIONS) -> Expected:
    recs = list(recs)
    if any(rec.status == "pending" for rec in recs):
        return Expected(failure=PENDING)
    kept, eligible, blocked = [], [], []
    for on in sorted({rec.date for rec in recs}):
        here = [rec for rec in recs if rec.date == on]
        found = [item for item in policies if applies(item, on)]
        if found:
            listed = set(found[0].origins)
            here = [rec for rec in here if rec.pair in listed]
            selectable = len(found[0].origins) == 1
        else:
            selectable = len({rec.pair for rec in here if rec.usable}) <= 1
        kept += here
        for rec in here:
            if rec.usable:
                (eligible if selectable else blocked).append(rec)
    # Equal-time resolution over the whole window: one value at an instant is a point, two or more a tie.
    values: dict[int, set] = {}
    dates_at: dict[int, set] = {}
    for rec in eligible:
        values.setdefault(rec.ns, set()).add(rec.mass)
        dates_at.setdefault(rec.ns, set()).add(rec.date)
    mine = [rec for rec in eligible if rec.date == day]
    points, ties = [], []
    for ns in sorted({rec.ns for rec in mine}):
        ids = tuple(sorted(rec.record_id for rec in mine if rec.ns == ns))
        if len(values[ns]) == 1:
            points.append(WeightPoint(ns, next(iter(values[ns])), ids))
        else:
            ties.append(WeightTie(ns, ids))
    latest = None
    if mine:
        last = max(rec.ns for rec in mine)
        latest = next((point for point in points if point.instant_ns == last), None)
    tied = {r for tie in ties for r in tie.record_ids}
    blocked_ids = {rec.record_id for rec in blocked}
    entries = []
    for rec in kept:
        if rec.date != day:
            continue
        current, _ = rec.selections()
        rid = rec.record_id
        if rec.status.startswith("conflict"):
            entries.append((rid, current, None, "in-conflict", None, None))
        elif rec.status.startswith("failed"):
            entries.append((rid, current, None, "failed", PV, None))
        elif rec.status in OUTCOME_KIND:
            standing = {"quarantine": "quarantined", "policy-pending": "policy-pending", "unmodeled": "unresolved"}
            entries.append((rid, current, rid * 100 + 2, standing[rec.status], PV, rec.outcome_identity))
        else:
            identity = revision_of(rec)[2]
            standing = "unresolved" if rid in tied or rid in blocked_ids else "contributing"
            entries.append((rid, current, rid * 100 + 1, standing, PV, identity))
    entries.sort()
    reported = set()
    if any(len(point.record_ids) >= 2 for point in points):
        reported.add("duplicate-grouped")
    if ties:
        reported.add("equal-time-conflict")
    if any(rec.date == day for rec in blocked):
        reported.add("selection-unresolved")
    counts = collections.Counter(entry[3] for entry in entries)
    if points:
        state = "partial" if any(counts[s] for s in STANDINGS[1:]) else "measured"
    elif not entries:
        state = "missing"
    else:
        state = next((s for s in ("failed", "quarantined", "policy-pending") if counts[s]), "unresolved")
    conditions = set(reported)
    if counts["in-conflict"]:
        conditions.add("source-conflict")
    if any(entry[3] == "contributing" and entry[5] != "none" for entry in entries):
        conditions.add("inferred-attribution")
    found = [item for item in policies if applies(item, day)]
    policy_id = found[0].policy_id if found else None
    body = WeightSeriesBody(latest, tuple(points), tuple(ties)) if points else None
    body_bytes = encoded(body_json(body)) if body is not None else None
    evidence_bytes = encoded({
        "contract_version": "summary-contract@1",
        "evidence": [{"record_id": str(e[0]), "selection_id": str(e[1]),
                      "outcome_id": None if e[2] is None else str(e[2]), "standing": e[3],
                      "processor_version": e[4], "policy_identity": e[5]} for e in entries],
    })
    header_bytes = encoded({
        "contract_version": "summary-contract@1",
        "derivation_version": V1,
        "measure": "weight-series",
        "record_type": "weight",
        "local_date": day.isoformat(),
        "processor_version": PV,
        "source_selection_policy": None if policy_id is None else str(policy_id),
        "fallback_timezone_identities": sorted({e[5] for e in entries if e[5] not in (None, "none")}),
        "primary_state": state,
        "evidence_conditions": sorted(conditions),
        "coverage": {standing: counts[standing] for standing in STANDINGS},
        "watermark": {"evidence_set_sha256": sha(evidence_bytes),
                      "positions": [position_json(p) for p in sorted(positions, key=lambda p: p.installation_id)]},
        "body_sha256": None if body_bytes is None else sha(body_bytes),
    })
    observations = tuple(sorted(
        (Observation(rec.record_id, 0, rec.kind, rec.origin, rec.ns, rec.mass) for rec in eligible),
        key=lambda o: o.record_id))
    across = any(len(dates_at[point.instant_ns]) >= 2 for point in points)
    return Expected(None, tuple(entries), frozenset(reported), policy_id, state, tuple(sorted(conditions)), body,
                    header_bytes, evidence_bytes, body_bytes, observations, across)


# ---- Generated windows ----

# (seconds into the UTC day, nanoseconds): shared and adjacent instants, near midnight and inside the day.
GEN_TIMES = ((1800, 0), (21731, 500_000_000), (26100, 0), (26100, 1), (43200, 0), (84600, 0), (86399, 999_999_999))
GEN_OFFSETS = ("+00:00", "+00:00", "+01:00", "-05:00", "+05:30", "+14:00", "-12:00", None)
GEN_MASSES = ("72500.5", "72610", "72499.99", "81234.567", "72500.12345678902")
GEN_STATUSES = ("usable",) * 12 + ("conflict", "conflict-failed", "failed", "failed-revision", "failed-quarantine",
                                   "quarantine", "quarantine", "policy-pending", "policy-pending", "unmodeled",
                                   "unmodeled")
GEN_ORIGINS = ((ORIGIN_A,), (ORIGIN_A,), (ORIGIN_A, ORIGIN_A, ORIGIN_A, ORIGIN_B), (ORIGIN_A, ORIGIN_B),
               (ORIGIN_A, ORIGIN_B, ORIGIN_C))
GEN_WINDOWS = 72


def spelled(on: date, seconds: int, fraction: int, rng: random.Random) -> str:
    """One instant, spelled with any fraction width that holds it exactly."""
    widths = [9] + [6] * (fraction % 1000 == 0) + [3] * (fraction % 10**6 == 0) + [0] * (fraction == 0)
    width = rng.choice(widths)
    clock = f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"
    tail = "" if width == 0 else "." + f"{fraction:09d}"[:width]
    return f"{on.isoformat()}T{clock}{tail}Z"


def generated_window(seed: int) -> tuple[list[Rec], tuple[SelectionPolicy, ...]]:
    rng = random.Random(seed)
    dates = [D + timedelta(days=k) for k in range(-2, 3)]
    size = rng.choice((0, 1, 2, 4, 8, 15, 25, 40, 40))
    origins = rng.choice(GEN_ORIGINS)
    masses = rng.sample(GEN_MASSES, rng.randrange(1, 4))
    recs = []
    for record_id in rng.sample(range(2, 500), size):
        seconds, fraction = rng.choice(GEN_TIMES)
        rec = Rec(record_id, spelled(rng.choice(dates), seconds, fraction, rng), rng.choice(masses),
                  rng.choice(origins), rng.choice(GEN_OFFSETS), rng.choice(GEN_STATUSES), rng.random() < 0.5,
                  rng.choice(("none", "none", FALLBACK)))
        if not dates[0] <= rec.date <= dates[-1]:
            rec = dataclasses.replace(rec, offset="+00:00")
        recs.append(rec)
    # In a quarter of the windows, some records share an origin string under another source-system kind. A separate
    # generator keeps the other windows as they were.
    kinds = random.Random(seed * 7 + 1)
    if seed % 4 == 0:
        recs = [dataclasses.replace(rec, kind=OTHER_KIND) if rec.origin == ORIGIN_A and kinds.random() < 0.35 else rec
                for rec in recs]
    policies = []
    if rng.random() < 0.55:
        cut = rng.randrange(1, 5)
        ids = rng.sample(range(1, 90), 2)
        choices = ((ORIGIN_A,), (ORIGIN_A,), (ORIGIN_B,), (ORIGIN_A, ORIGIN_B))
        if rng.random() < 0.75:
            first = rng.choice((None, dates[rng.randrange(0, cut)]))
            policies.append(policy(ids[0], first, dates[cut - 1], *rng.choice(choices)))
        if rng.random() < 0.6:
            last = rng.choice((None, dates[rng.randrange(cut, 5)]))
            policies.append(policy(ids[1], dates[cut], last, *rng.choice(choices)))
    return recs, tuple(policies)


def generated_windows() -> list[tuple[list[Rec], tuple[SelectionPolicy, ...]]]:
    return [generated_window(3_000 + seed) for seed in range(GEN_WINDOWS)]


# ---- Scenarios for the subprocess tests ----

def scenario_inputs() -> list[tuple[str, object]]:
    """Calls whose results are compared across processes: valid days, refusals, windows, and decodes."""
    later = "2026-01-15T08:00:00.000000001Z"
    days = [
        [Rec(41, "2026-01-15T07:15:00Z"), Rec(57, "2026-01-15T07:15:00.000Z", origin=ORIGIN_A),
         Rec(40, "2026-01-15T06:02:11.500Z", "72610"), Rec(9, later, status="quarantine"),
         Rec(10, "2026-01-15T23:30:00Z", offset="+01:00"), Rec(100, "2026-01-15T05:00:00Z", offset=None)],
        [Rec(3, "2026-01-15T07:15:00Z"), Rec(4, "2026-01-15T07:15:00Z", "72499.99"),
         Rec(5, "2026-01-15T06:00:00Z"), Rec(6, "2026-01-15T05:00:00Z", status="conflict")],
        [Rec(7, origin=ORIGIN_A), Rec(8, "2026-01-15T08:00:00Z", origin=ORIGIN_B), Rec(11, status="unmodeled")],
        [vector_rec("weight-minimal", 77), vector_rec("weight-maximal", 78), vector_rec("weight-other-context", 97)],
    ]
    out: list[tuple[str, object]] = []
    for recs in days:
        out.append(("derive", dict(local_date=D, processor_version=PV, evidence=evidence(recs),
                                   policies=(policy(5, None, D + timedelta(days=1), ORIGIN_A),), positions=POSITIONS)))
        out.append(("derive", dict(local_date=D, processor_version=PV, evidence=evidence(recs), policies=(),
                                   positions=POSITIONS)))
    seed_recs, seed_policies = generated_window(3_007)
    out.append(("derive", dict(local_date=D, processor_version=PV, evidence=evidence(seed_recs),
                               policies=seed_policies, positions=POSITIONS)))
    good = evidence(days[0])
    refusals = [
        dict(evidence=good + [dataclasses.replace(good[0], origin="")]),
        dict(evidence=good + [evidence_of(Rec(12, status="pending"))]),
        dict(evidence=good, processor_version="interpret-weight@2"),
        dict(evidence=good, positions=()),
        dict(evidence=good + [header_edit(evidence_of(Rec(13)), lambda v: v.__setitem__("origin", ORIGIN_B))]),
        dict(evidence=[evidence_of(Rec(14, "2026-01-19T07:00:00Z"))]),
        dict(evidence=good, policies=(policy(1, None, D, ORIGIN_A), policy(2, D, None, ORIGIN_A))),
    ]
    for change in refusals:
        kwargs = dict(local_date=D, processor_version=PV, evidence=good, policies=(), positions=POSITIONS)
        kwargs.update(change)
        out.append(("derive", kwargs))
    out.append(("window", dict(local_date=D, evidence=good)))
    out.append(("window", dict(local_date=date(1, 1, 1), evidence=())))
    out.append(("window", dict(local_date=D, evidence=good + [dataclasses.replace(good[0], selection_kind="x")])))
    out.append(("decode", crafted_summary(b'{"latest":null,"points":[],"ties":[]}', derivation="derive-weight-series@2")))
    return out


def plain_body(body: WeightSeriesBody | None):
    if body is None:
        return None

    def point(p):
        return [p.instant_ns, repr(p.weight_grams), list(p.record_ids)]

    return [None if body.latest is None else point(body.latest), [point(p) for p in body.points],
            [[t.instant_ns, list(t.record_ids)] for t in body.ties]]


def scenario_text(inputs=None) -> str:
    """Every scenario run, rendered as text for comparison across processes and runs."""
    out = []
    for kind, argument in (scenario_inputs() if inputs is None else inputs):
        try:
            if kind == "derive":
                given = dict(argument)
                # A frozenset's iteration order follows the hash seed.
                given["evidence"] = frozenset(given["evidence"])
                given["policies"] = frozenset(given["policies"])
                summary = derive_weight_series(**given)
                out.append([sha(summary.header_bytes), sha(summary.evidence_bytes),
                            None if summary.body_bytes is None else summary.body_bytes.decode("utf-8"),
                            plain_body(decode_weight_series_body(summary))])
            elif kind == "window":
                out.append([value.isoformat() for value in evidence_window(**argument)])
            else:
                out.append(plain_body(decode_weight_series_body(argument)))
        except WeightSeriesFailure as failure:
            out.append(list(failure.args))
    return json.dumps(out)


def run_python(code: str, env_updates: dict[str, str]) -> tuple[str, str]:
    env = dict(os.environ)
    env.update(env_updates)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(HERE), env.get("PYTHONPATH", "")]))
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=str(ROOT),
                          timeout=600)
    if done.returncode != 0:
        raise AssertionError(f"subprocess failed ({done.returncode}):\n{done.stderr[-3000:]}")
    return done.stdout, done.stderr


def crafted_summary(body: bytes | None, *, derivation: str = V1, measure: str = "weight-series",
                    record_type: str = "weight", processor: str = PV, standing: str = "contributing") -> HealthSummary:
    """A summary built directly through summary-contract@1, with a body this suite wrote."""
    return summary_contract.build_summary(
        measure=measure, record_type=record_type, local_date=D, derivation_version=derivation,
        processor_version=processor, source_selection_policy=None,
        evidence=(summary_contract.EvidenceEntry(9, 903, 901, standing, processor, "none"),),
        reported_conditions=(), positions=POSITIONS, body=body)


# ---- Stand-ins for upstream calls (R14, R16) ----

class Spy:
    """Calls through to the original, recording each call; refuses call number `refuse_at`."""

    def __init__(self, original, refuse_at: int | None = None, failure=None) -> None:
        self.original, self.refuse_at, self.failure, self.calls = original, refuse_at, failure, []

    def __call__(self, *args, **kwargs):
        # One-shot iterables are read once here, so the record and the original call see the same values.
        args = tuple(list(a) if isinstance(a, collections.abc.Iterator) else a for a in args)
        kwargs = {k: list(v) if isinstance(v, collections.abc.Iterator) else v for k, v in kwargs.items()}
        self.calls.append((args, kwargs))
        if self.refuse_at == len(self.calls):
            try:
                # The refusal carries the call's own input as context, as a careless upstream might.
                raise ValueError(MARKER_ORIGIN, args, kwargs)
            except ValueError:
                raise self.failure()
        return self.original(*args, **kwargs)


@contextlib.contextmanager
def replaced(module, name: str, replacement):
    original = getattr(module, name)
    setattr(module, name, replacement)
    try:
        yield
    finally:
        setattr(module, name, original)


def counted_calls(module, name: str, operation, kwargs) -> int:
    """How many times the operation calls `module.name` for these arguments, when nothing refuses."""
    spy = Spy(getattr(module, name))
    with replaced(module, name, spy):
        operation(**kwargs)
    return len(spy.calls)


def upstream_refusal(module, name: str):
    """A factory for the named refusal the upstream module raises."""
    if module is summary_contract:
        return lambda: summary_contract.SummaryContractFailure("summary-state-inconsistent")
    return lambda: duplicate_observation_contract.DuplicateObservationFailure("duplicate-observation-input-invalid")


# ---- Health-data-free failures (R16) ----

CONSTANT_TEXT = {HC, PV, V1, "none", "revision", "quarantine", "policy-pending", "unmodeled", "projection", "conflict",
                 "weight", "weight-series", "summary-contract@1", *summary_contract.PRIMARY_STATES,
                 *summary_contract.STANDINGS, *summary_contract.EVIDENCE_CONDITIONS}


def marker_recs() -> list[Rec]:
    """Valid records carrying every marker: a group, a tie, a quarantined record, and a fallback attribution."""
    return [
        Rec(MARKER_RECORD, MARKER_INSTANT, MARKER_GRAMS, MARKER_ORIGIN),
        Rec(MARKER_RECORD + 1, MARKER_INSTANT, MARKER_GRAMS, MARKER_ORIGIN),
        Rec(MARKER_RECORD + 2, MARKER_LATER, MARKER_GRAMS, MARKER_ORIGIN),
        Rec(MARKER_RECORD + 3, MARKER_LATER, MARKER_OTHER_GRAMS, MARKER_ORIGIN),
        Rec(MARKER_RECORD + 4, MARKER_INSTANT, MARKER_GRAMS, MARKER_ORIGIN, status="quarantine"),
        Rec(MARKER_RECORD + 5, "2031-07-29T06:15:31.415926535Z", MARKER_GRAMS, MARKER_ORIGIN, offset=None),
    ]


MARKER_POSITIONS = (DeliveryPosition(MARKER_INSTALLATION, 7_182_818, datetime(2031, 7, 30, 1, tzinfo=UTC),
                                     datetime(2031, 7, 30, 1, 0, 2, tzinfo=UTC)),)


def marker_texts() -> tuple[str, ...]:
    texts = {MARKER_ORIGIN, MARKER_GRAMS, MARKER_OTHER_GRAMS, "73141.5926", "2031-07-29", "2031, 7, 29", "07:15:31",
             "07:15:32", "415926535", str(epoch_ns(MARKER_INSTANT)), str(epoch_ns(MARKER_LATER)),
             MARKER_INSTALLATION, "7182818"}
    texts.update(str(MARKER_RECORD + k) for k in range(8))
    return tuple(sorted(texts))


def marker_kwargs(**change) -> dict:
    kwargs = dict(local_date=MARKER_DAY, processor_version=PV, evidence=evidence(marker_recs()),
                  policies=[policy(MARKER_RECORD, MARKER_DAY - timedelta(days=1), MARKER_DAY, MARKER_ORIGIN)],
                  positions=MARKER_POSITIONS)
    kwargs.update(change)
    return kwargs


def failure_cases() -> list[tuple[str, str, object, dict, list]]:
    """Each refusal among marker inputs: (name, failure, operation, arguments, replacements)."""
    items = evidence(marker_recs())
    first = items[0]

    def add(item):
        return items + [item]

    cases = [
        ("record_id", INVALID, derive_weight_series, marker_kwargs(evidence=add(
            dataclasses.replace(first, record_id=str(MARKER_RECORD + 7)))), []),
        ("element", INVALID, derive_weight_series, marker_kwargs(evidence=add(dataclasses.astuple(first))), []),
        ("duck-typed element", INVALID, derive_weight_series, marker_kwargs(evidence=add(
            types.SimpleNamespace(**{f.name: getattr(first, f.name) for f in dataclasses.fields(first)}))), []),
        ("header origin", INVALID, derive_weight_series, marker_kwargs(evidence=[
            header_edit(first, lambda v: v.__setitem__("origin", MARKER_ORIGIN + "-b"))] + items[1:]), []),
        ("duplicate header key", INVALID, derive_weight_series, marker_kwargs(evidence=[with_revision_bytes(
            first, header=b'{"origin":"' + MARKER_ORIGIN.encode() + b'",' + first.last_revision.revision.header_bytes[1:])]
            + items[1:]), []),
        ("body", INVALID, derive_weight_series, marker_kwargs(evidence=[
            body_edit(first, b'{"origin":"' + MARKER_ORIGIN.encode() + b'","weight_grams":' + MARKER_GRAMS.encode()
                      + b'}')] + items[1:]), []),
        ("interval header", INVALID, derive_weight_series, marker_kwargs(evidence=[
            header_edit(first, lambda v: v["time"].__setitem__("shape", "interval"))] + items[1:]), []),
        ("repeated record", INVALID, derive_weight_series, marker_kwargs(evidence=add(
            evidence_of(Rec(MARKER_RECORD, MARKER_LATER, MARKER_GRAMS, MARKER_ORIGIN, status="quarantine")))), []),
        ("overlapping policies", INVALID, derive_weight_series, marker_kwargs(policies=[
            policy(MARKER_RECORD, None, MARKER_DAY, MARKER_ORIGIN), policy(MARKER_RECORD + 1, MARKER_DAY, None,
                                                                           MARKER_ORIGIN)]), []),
        ("outside the window", INVALID, derive_weight_series, marker_kwargs(evidence=add(evidence_of(
            Rec(MARKER_RECORD + 6, "2031-08-01T07:15:31.415926535Z", MARKER_GRAMS, MARKER_ORIGIN)))), []),
        ("not the last revision", INVALID, derive_weight_series, marker_kwargs(evidence=[
            dataclasses.replace(first, outcome=dataclasses.replace(first.outcome, outcome_id=MARKER_RECORD + 7))]
            + items[1:]), []),
        ("positions", INVALID, derive_weight_series, marker_kwargs(positions=(DeliveryPosition(
            MARKER_INSTALLATION, 7_182_818, datetime(2031, 7, 30, 1, tzinfo=UTC), datetime(2031, 7, 30, tzinfo=UTC)),)),
         []),
        ("local_date", INVALID, derive_weight_series, marker_kwargs(local_date=datetime(2031, 7, 29, tzinfo=UTC)), []),
        ("non-iterable evidence", INVALID, derive_weight_series, marker_kwargs(evidence=first), []),
        ("processor", UNSUPPORTED, derive_weight_series, marker_kwargs(processor_version="interpret-weight@2"), []),
        ("pending", PENDING, derive_weight_series, marker_kwargs(evidence=add(evidence_of(
            Rec(MARKER_RECORD + 6, MARKER_INSTANT, MARKER_GRAMS, MARKER_ORIGIN, status="pending")))), []),
        ("window element", INVALID, evidence_window,
         dict(local_date=MARKER_DAY, evidence=add(dataclasses.replace(first, origin=None))), []),
        ("decoder derivation", INVALID, decode_weight_series_body,
         dict(summary=crafted_summary(encoded(marker_body_json()), derivation="derive-weight-series@2")), []),
        ("decoder body", INVALID, decode_weight_series_body,
         dict(summary=crafted_summary(encoded(dict(marker_body_json(), points=marker_body_json()["points"][::-1])))),
         []),
    ]
    for module, name in ((summary_contract, "build_summary"), (duplicate_observation_contract, "resolve")):
        kwargs = marker_kwargs()
        calls = counted_calls(module, name, derive_weight_series, kwargs)
        stand_in = Spy(getattr(module, name), calls, upstream_refusal(module, name))
        cases.append((f"{name} refusal", INVARIANT, derive_weight_series, kwargs, [(module, name, stand_in)]))
    return cases


def marker_body_json() -> dict:
    later, earlier = epoch_ns(MARKER_LATER), epoch_ns(MARKER_INSTANT)
    return body_json(WeightSeriesBody(
        WeightPoint(later, float(MARKER_GRAMS), (MARKER_RECORD + 2,)),
        (WeightPoint(earlier, float(MARKER_GRAMS), (MARKER_RECORD, MARKER_RECORD + 1)),
         WeightPoint(later, float(MARKER_GRAMS), (MARKER_RECORD + 2,))), ()))


def referents(value) -> list:
    """The objects `value` holds, for the kinds of holder the walker can open (R16).

    Containers, dict views, dataclasses, objects with a `__dict__` or `__slots__`, exceptions (their arguments,
    context, cause, and traceback), tracebacks and frames (their locals), generators and coroutines (their frame's
    locals), functions (defaults, keyword defaults, and closure cells), cells, bound methods (`__self__` and
    `__func__`), built-in bound methods and method wrappers (`__self__`), `functools.partial`, weak references, and
    built-in iterators whose `__reduce__` names what they iterate. It cannot open itertools iterators, which lost
    `__reduce__` in Python 3.14, or other C-level objects that expose nothing.
    """
    if value is None or isinstance(value, (str, bytes, int, float, complex, type, types.ModuleType)):
        return []
    if isinstance(value, dict):
        return [*value.keys(), *value.values()]
    if isinstance(value, (list, tuple, set, frozenset, collections.deque, collections.abc.KeysView,
                          collections.abc.ValuesView, collections.abc.ItemsView)):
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
        return [*(value.__defaults__ or ()), *(value.__kwdefaults__ or {}).values(), *(value.__closure__ or ())]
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
        for name in ((slots,) if isinstance(slots, str) else slots):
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


def input_objects(arguments: dict) -> set[int]:
    """Identities of the arguments and everything inside them, apart from small numbers and shared constant text."""
    found: list = [arguments]

    def visit(value) -> None:
        if value is None or type(value) is bool or (type(value) is int and abs(value) <= 256):
            return
        if type(value) is str and value in CONSTANT_TEXT:
            return
        found.append(value)
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            for f in dataclasses.fields(value):
                visit(getattr(value, f.name))
        elif isinstance(value, (list, tuple, set, frozenset)):
            for item in value:
                visit(item)
        elif isinstance(value, types.SimpleNamespace):
            for item in vars(value).values():
                visit(item)

    for value in arguments.values():
        visit(value)
    return {id(item) for item in found}


# ---- Checks ----

def default_kwargs(**change) -> dict:
    kwargs = dict(local_date=D, processor_version=PV, evidence=[], policies=(), positions=POSITIONS)
    kwargs.update(change)
    return kwargs


class Checks(unittest.TestCase):
    maxDiff = None

    def derived(self, recs, policies=(), day: date = D, positions=POSITIONS, given=None,
                processor_version: str = PV) -> tuple[HealthSummary, Expected]:
        """Derive, compare every byte with the model, decode the body, and return both."""
        recs = list(recs)
        expected = model(recs, policies, day, positions)
        self.assertIsNone(expected.failure, "the scenario is valid")
        summary = derive_weight_series(local_date=day, processor_version=processor_version,
                                       evidence=evidence(recs) if given is None else given, policies=policies,
                                       positions=positions)
        self.assertIs(type(summary), HealthSummary)
        if summary.evidence_bytes != expected.evidence_bytes or summary.header_bytes != expected.header_bytes:
            self.assertEqual(json.loads(summary.evidence_bytes), json.loads(expected.evidence_bytes))
            self.assertEqual(json.loads(summary.header_bytes), json.loads(expected.header_bytes))
        self.assertEqual(summary.evidence_bytes, expected.evidence_bytes)
        self.assertEqual(summary.header_bytes, expected.header_bytes)
        if summary.body_bytes != expected.body_bytes and summary.body_bytes and expected.body_bytes:
            self.assertEqual(json.loads(summary.body_bytes), json.loads(expected.body_bytes))
        self.assertEqual(summary.body_bytes, expected.body_bytes)
        self.assertEqual(summary.summary_sha256, sha(expected.header_bytes))
        self.check_body(decode_weight_series_body(summary), expected.body)
        return summary, expected

    def check_body(self, actual, expected) -> None:
        self.assertEqual(actual, expected)
        if expected is None:
            self.assertIsNone(actual)
            return
        self.assertIs(type(actual), WeightSeriesBody)
        self.assertIs(type(actual.points), tuple)
        self.assertIs(type(actual.ties), tuple)
        points = list(actual.points) + ([] if actual.latest is None else [actual.latest])
        for point, model_point in zip(points, list(expected.points) + ([] if expected.latest is None else
                                                                       [expected.latest])):
            self.assertIs(type(point), WeightPoint)
            self.assertIs(type(point.instant_ns), int)
            self.assertIs(type(point.weight_grams), float)
            self.assertEqual(bits(point.weight_grams), bits(model_point.weight_grams))
            self.assertIs(type(point.record_ids), tuple)
            self.assertTrue(all(type(r) is int for r in point.record_ids))
        for tie in actual.ties:
            self.assertIs(type(tie), WeightTie)
            self.assertIs(type(tie.instant_ns), int)
            self.assertIs(type(tie.record_ids), tuple)

    def refused(self, failure: str, operation=derive_weight_series, **kwargs) -> None:
        if operation is derive_weight_series:
            kwargs = default_kwargs(**kwargs)
        with self.assertRaises(Exception) as caught:
            operation(**kwargs)
        self.assertIs(type(caught.exception), WeightSeriesFailure, repr(caught.exception))
        self.assertEqual(caught.exception.args, (failure,))
        self.assertEqual(caught.exception.failure, failure)

    def standings(self, summary: HealthSummary) -> dict[int, str]:
        return {int(entry["record_id"]): entry["standing"] for entry in json.loads(summary.evidence_bytes)["evidence"]}

    def body(self, summary: HealthSummary) -> dict:
        return json.loads(summary.body_bytes)

    def assert_marker_free(self, text: str) -> None:
        for marker in marker_texts():
            self.assertNotIn(marker, text)


# ---- R1 ----

class R1GovernedScopeContract(unittest.TestCase):
    def test_contract_shape_and_dependencies(self) -> None:
        self.assertEqual((CONTRACT["contract_schema"], CONTRACT["scope"], CONTRACT["version"], CONTRACT["kind"]),
                         (1, "derive-weight-series", "1", "leaf"))
        self.assertEqual(CONTRACT["dependencies"], [{"scope": "summary-contract", "version": "1"},
                                                    {"scope": "duplicate-observation-contract", "version": "1"},
                                                    {"scope": "interpret-weight", "version": "1"}])
        self.assertEqual([(item["name"], item["outcome"]) for item in CONTRACT["named_failures"]], [
            ("weight-series-input-invalid", "invariant-refusal"),
            ("weight-series-processor-unsupported", "refusal"),
            ("weight-series-evidence-pending", "retryable"),
            ("weight-series-invariant-violated", "invariant-refusal"),
        ])
        self.assertEqual([item["name"] for item in CONTRACT["inputs"]], [
            "local_date", "processor_version", "weight_evidence", "source_selection_policies", "watermark_positions"])
        self.assertEqual({item["mode"] for item in CONTRACT["inputs"]}, {"pure"})
        self.assertEqual(CONTRACT["observable_effects"], [])
        oracle = CONTRACT["acceptance_oracle"]
        self.assertEqual(oracle["specification"], "packs/derive-weight-series-1.spec.md")
        self.assertEqual(oracle["executable_tests"], {"python": "tests/acceptance/test_derive_weight_series_1.py"})
        self.assertEqual(oracle["runner"], "tests/acceptance/run_derive_weight_series_1.sh")
        self.assertEqual(oracle["languages"], ["python"])

    def test_effects_declaration_is_empty(self) -> None:
        self.assertEqual(EFFECTS, {"effects_format": 1, "effects": []})

    def test_scope_map_row_does_not_contradict_contract(self) -> None:
        row = next(line for line in SCOPE_MAP.splitlines() if line.startswith("| `derive-weight-series` |"))
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        self.assertEqual(cells[1], "leaf")
        self.assertEqual(set(re.findall(r"`([a-z0-9-]+)`", cells[-1])),
                         {item["scope"] for item in CONTRACT["dependencies"]})
        # Decisions 2, 6, and 13, as the row now reads.
        self.assertIn("two local dates", row)
        self.assertIn("no latest point", row)
        self.assertIn("selection-unresolved", row)


# ---- R2 ----

class R2PureDeterministicOrderIndependent(Checks):
    def test_result_ignores_input_order(self) -> None:
        recs = [Rec(41, "2026-01-15T07:15:00Z"), Rec(57, "2026-01-15T07:15:00.000000000Z"),
                Rec(40, "2026-01-15T06:02:11.500Z", "72610"), Rec(9, "2026-01-15T08:00:00Z", status="quarantine"),
                Rec(10, "2026-01-15T23:30:00Z", "72499.99", offset="+01:00")]
        policies = (policy(3, None, D, ORIGIN_A), policy(4, D + timedelta(days=1), None, ORIGIN_A))
        first, _ = self.derived(recs, policies)
        items = evidence(recs)
        for order in itertools.permutations(items):
            for policy_order in (policies, policies[::-1]):
                self.assertEqual(derive_weight_series(local_date=D, processor_version=PV, evidence=list(order),
                                                      policies=list(policy_order), positions=POSITIONS), first)
        for recs, policies in generated_windows()[:12]:
            expected, _ = self.derived(recs, policies)
            rng = random.Random(len(recs))
            items = evidence(recs)
            for _ in range(4):
                shuffled = list(items)
                rng.shuffle(shuffled)
                self.assertEqual(derive_weight_series(local_date=D, processor_version=PV, evidence=shuffled,
                                                      policies=policies[::-1], positions=POSITIONS), expected)
            copies = [dataclasses.replace(item) for item in reversed(items)]
            for given in (copies, tuple(items), iter(items), (item for item in items), frozenset(items)):
                self.assertEqual(derive_weight_series(local_date=D, processor_version=PV, evidence=given,
                                                      policies=iter(policies), positions=POSITIONS), expected)

    def test_result_ignores_hash_seed_and_host_timezone(self) -> None:
        inputs = scenario_inputs()
        expected = scenario_text(inputs)
        code = "import test_derive_weight_series_1 as t; print(t.scenario_text())"
        for settings in (
            {"TZ": "America/Los_Angeles", "LC_ALL": "C", "LANG": "C", "PYTHONHASHSEED": "1"},
            {"TZ": "Asia/Kolkata", "LC_ALL": "en_US.UTF-8", "LANG": "en_US.UTF-8", "PYTHONHASHSEED": "2"},
            {"TZ": "Pacific/Chatham", "LC_ALL": "de_DE.UTF-8", "LANG": "de_DE.UTF-8", "PYTHONHASHSEED": "3"},
        ):
            with self.subTest(**settings):
                stdout, _ = run_python(code, settings)
                self.assertEqual(stdout.strip().splitlines()[-1], expected)

    def test_operations_read_no_clock_or_io(self) -> None:
        scenario_text()
        code = r"""
import json, os, sys, time, logging, zoneinfo
# Modules an implementation commonly needs are imported first, and the published modules this unit uses.
import hashlib, re, decimal, fractions, dataclasses, typing, collections, functools, itertools, math, unicodedata
import copy, enum, struct, base64, datetime, string, operator, bisect, heapq, io, traceback, types, inspect
import contextlib, pathlib, sqlite3, shutil, importlib.resources, collections.abc, numbers, codecs, unittest
import locale, calendar, _strptime, json.decoder, json.encoder, binascii, textwrap, weakref, array, ipaddress
import random, signal, subprocess, statistics, tzdata
import activity_tracker_portal.summary_contract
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
        # A module's own top-level code may read the environment while it is being imported.
        if not loading():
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
import activity_tracker_portal.derive_weight_series as module
import test_derive_weight_series_1 as t
# The scenarios' revisions are built by the published processor before the calls begin.
inputs = t.scenario_inputs()
# Both the text mapping and, where the platform has one, the bytes mapping are guarded, so os.getenv and
# os.getenvb are covered too.
original = os.environ
os.environ = Environ(original)
original_bytes = os.environb if os.supports_bytes_environ else None
if original_bytes is not None:
    os.environb = Environ(original_bytes)
phase[0] = "calls"
first = t.scenario_text(inputs)
second = t.scenario_text(inputs)
phase[0] = "done"
os.environ = original
if original_bytes is not None:
    os.environb = original_bytes
print(json.dumps({"events": events, "clock": clocks, "environment": environment_reads, "logs": records,
                  "same": first == second, "refusals": first.count("weight-series-")}))
"""
        stdout, stderr = run_python(code, {"TZ": "Europe/London"})
        self.assertEqual(stderr, "")
        self.assertEqual(len(stdout.strip().splitlines()), 1, stdout)
        report = json.loads(stdout)
        # Both runs took the refusal paths: seven refused derivations, one refused window, and one refused decode.
        self.assertGreaterEqual(report.pop("refusals"), 9)
        self.assertEqual(report, {"events": [], "clock": [], "environment": [], "logs": [], "same": True})

    def test_input_is_not_mutated(self) -> None:
        for recs, policies in generated_windows()[:16]:
            items = evidence(recs)
            given, given_policies = list(items), list(policies)
            before = [(id(item), repr(dataclasses.astuple(item))) for item in given]
            policies_before = [(id(item), repr(dataclasses.astuple(item))) for item in given_policies]
            self.derived(recs, policies, given=given)
            self.assertEqual([(id(item), repr(dataclasses.astuple(item))) for item in given], before)
            self.assertEqual([(id(item), repr(dataclasses.astuple(item))) for item in given_policies], policies_before)
        positions = (POSITIONS[0], DeliveryPosition("installation-0", 3, datetime(2026, 1, 16, tzinfo=UTC),
                                                    datetime(2026, 1, 16, 1, tzinfo=UTC)))
        kept = tuple(positions)
        self.derived([Rec(1)], positions=positions)
        self.assertEqual(positions, kept)
        self.assertEqual([p.installation_id for p in positions], ["installation-a", "installation-0"])

    def test_values_are_frozen(self) -> None:
        revision_bytes = RevisionBytes(b"{}", b"{}")
        outcome = WeightOutcome(1, "revision", PV, "none", revision_bytes)
        point = WeightPoint(1, 72500.5, (1,))
        values = (
            revision_bytes,
            outcome,
            WeightEvidence(1, HC, ORIGIN_A, 2, "projection", outcome, False, outcome),
            SelectionPolicy(1, None, D, ((HC, ORIGIN_A),)),
            point,
            WeightTie(1, (1, 2)),
            WeightSeriesBody(point, (point,), ()),
        )
        expected_fields = {
            RevisionBytes: ["header_bytes", "body_bytes"],
            WeightOutcome: ["outcome_id", "kind", "processor_version", "policy_identity", "revision"],
            WeightEvidence: ["record_id", "source_system_kind", "origin", "selection_id", "selection_kind", "outcome",
                             "job_failed", "last_revision"],
            SelectionPolicy: ["policy_id", "first_date", "last_date", "origins"],
            WeightPoint: ["instant_ns", "weight_grams", "record_ids"],
            WeightTie: ["instant_ns", "record_ids"],
            WeightSeriesBody: ["latest", "points", "ties"],
        }
        for value in values:
            with self.subTest(type(value).__name__):
                self.assertTrue(dataclasses.is_dataclass(value))
                self.assertTrue(type(value).__dataclass_params__.frozen)
                names = [item.name for item in dataclasses.fields(value)]
                self.assertEqual(names, expected_fields[type(value)])
                for name in names:
                    with self.assertRaises(dataclasses.FrozenInstanceError):
                        setattr(value, name, None)
        self.assertEqual(set(expected_fields), {type(value) for value in values})
        self.assertTrue(issubclass(WeightSeriesFailure, Exception))
        failure = WeightSeriesFailure(INVALID)
        self.assertEqual((failure.args, failure.failure), ((INVALID,), INVALID))


# ---- R3 ----

class R3Constants(unittest.TestCase):
    def test_constants_are_exact(self) -> None:
        self.assertEqual(DERIVATION_VERSION, "derive-weight-series@1")
        self.assertEqual(MEASURE, "weight-series")
        self.assertEqual(RECORD_TYPE, "weight")
        self.assertEqual(PROCESSOR_VERSION, "interpret-weight@1")
        self.assertEqual(WINDOW_DAYS, 2)
        self.assertEqual(FAILURES, ("weight-series-input-invalid", "weight-series-processor-unsupported",
                                    "weight-series-evidence-pending", "weight-series-invariant-violated"))
        for value in (DERIVATION_VERSION, MEASURE, RECORD_TYPE, PROCESSOR_VERSION):
            self.assertIs(type(value), str)
        self.assertIs(type(WINDOW_DAYS), int)
        self.assertIs(type(FAILURES), tuple)

    def test_constants_match_published_units(self) -> None:
        self.assertIn(MEASURE, summary_contract.MEASURES)
        self.assertIn(RECORD_TYPE, summary_contract.MEASURES[MEASURE])
        self.assertEqual(PROCESSOR_VERSION, PROCESSOR.processor_version)
        self.assertEqual(RECORD_TYPE, PROCESSOR.record_type)
        self.assertEqual([item["name"] for item in CONTRACT["named_failures"]], list(FAILURES))


# ---- R4 ----

class R4InputValidation(Checks):
    def base(self) -> list[Rec]:
        return [Rec(1, "2026-01-15T07:15:00Z"), Rec(2, "2026-01-15T08:00:00Z", status="quarantine", newer_selection=True),
                Rec(3, "2026-01-15T06:00:00Z", status="conflict")]

    def test_each_field_domain_is_checked(self) -> None:
        recs = self.base()
        items = evidence(recs)
        usable, quarantined = items[0], items[1]
        self.derived(recs)
        revision_bytes = usable.last_revision.revision
        quarantine_outcome = quarantined.outcome

        def revised(**change):
            # The current revision and the last revision change together, so only the domain is wrong.
            outcome = dataclasses.replace(usable.last_revision, **change)
            return dataclasses.replace(usable, outcome=outcome, last_revision=outcome)

        bad_items = {
            "record_id": [dataclasses.replace(usable, record_id=value) for value in (0, -1, True, 1.0, "1", None,
                                                                                       Decimal(1))],
            "selection_id": [dataclasses.replace(usable, selection_id=value) for value in (0, -103, 103.0, "103", None)],
            "source_system_kind": [dataclasses.replace(usable, source_system_kind=value)
                                   for value in ("", None, HC.encode(), 1)],
            "origin": [dataclasses.replace(usable, origin=value) for value in ("", None, ORIGIN_A.encode(), 1)],
            "selection_kind": [dataclasses.replace(usable, selection_kind=value)
                               for value in ("Projection", "source-conflict", "", None)],
            "outcome": [dataclasses.replace(usable, outcome=value)
                        for value in ("revision", revision_bytes, dataclasses.astuple(usable.outcome), 1)],
            "job_failed": [dataclasses.replace(usable, job_failed=value) for value in (None, 0, 1, "false")],
            "last_revision": [dataclasses.replace(quarantined, last_revision=value)
                              for value in (None, quarantine_outcome, revision_bytes,
                                            dataclasses.astuple(quarantined.last_revision))],
            "outcome_id": [revised(outcome_id=value) for value in (0, -1, True, "101", None, 101.0)],
            "kind": [revised(kind=value) for value in ("Revision", "canonical-revision", "", None)],
            "processor_version": [revised(processor_version=value) for value in ("", None, 1)],
            "policy_identity": [revised(policy_identity=value) for value in ("", None, 1)],
            "revision": [revised(revision=value) for value in (None, (revision_bytes.header_bytes,
                                                                      revision_bytes.body_bytes))]
            + [dataclasses.replace(quarantined, outcome=dataclasses.replace(quarantine_outcome, revision=revision_bytes))],
            "quarantine outcome_id": [dataclasses.replace(quarantined, outcome=dataclasses.replace(
                quarantine_outcome, outcome_id=value)) for value in (0, True, "202", None)],
            "quarantine kind": [dataclasses.replace(quarantined, outcome=dataclasses.replace(
                quarantine_outcome, kind=value)) for value in ("Quarantine", "quarantined", "policy_pending", None)],
            "quarantine policy_identity": [dataclasses.replace(quarantined, outcome=dataclasses.replace(
                quarantine_outcome, policy_identity=value)) for value in ("", None)],
            "header_bytes": [with_revision_bytes(usable, header=value) for value in (
                revision_bytes.header_bytes.decode(), bytearray(revision_bytes.header_bytes),
                memoryview(revision_bytes.header_bytes))],
            "body_bytes": [with_revision_bytes(usable, body=value) for value in (
                revision_bytes.body_bytes.decode(), bytearray(revision_bytes.body_bytes))],
        }
        for name, cases in bad_items.items():
            for number, bad in enumerate(cases):
                with self.subTest(field=name, case=number):
                    others = [item for item in items if item.record_id != bad.record_id]
                    self.refused(INVALID, evidence=[bad])
                    self.refused(INVALID, evidence=others + [bad])
                    self.refused(INVALID, evidence=[bad] + others)
                    self.refused(INVALID, evidence_window, local_date=D, evidence=others + [bad])
        bad_policies = {
            "policy_id": [policy(value, None, None, ORIGIN_A) for value in (0, -1, True, "3", None, 3.0)],
            "first_date": [SelectionPolicy(3, value, None, ((HC, ORIGIN_A),))
                           for value in (datetime(2026, 1, 15), "2026-01-15", 0)],
            "last_date": [SelectionPolicy(3, None, value, ((HC, ORIGIN_A),))
                          for value in (datetime(2026, 1, 15), "2026-01-15", 0)],
            "origins": [SelectionPolicy(3, None, None, value) for value in (
                (), None, HC, ((HC,),), ((HC, ORIGIN_A, "x"),), ((HC, ""),), (("", ORIGIN_A),), ((HC, None),),
                ((None, ORIGIN_A),), ((HC, ORIGIN_A), (HC, ORIGIN_A)), ((HC, ORIGIN_A.encode()),))],
            "dates": [policy(3, D + timedelta(days=1), D, ORIGIN_A), policy(3, D, D - timedelta(days=3), ORIGIN_A)],
        }
        for name, cases in bad_policies.items():
            for number, bad in enumerate(cases):
                with self.subTest(field=name, case=number):
                    self.refused(INVALID, evidence=items, policies=(bad,))
                    self.refused(INVALID, evidence=[], policies=[policy(9, None, D - timedelta(days=5), ORIGIN_A), bad])
        arguments = {
            "local_date": (datetime(2026, 1, 15), datetime(2026, 1, 15, tzinfo=UTC), "2026-01-15", None, 20260115),
            "evidence": (None, 5, usable, [None], [dataclasses.astuple(usable)], ["evidence"], "evidence"),
            "policies": (None, 5, policy(3, None, None, ORIGIN_A), [None], [("policy",)]),
        }
        for name, values in arguments.items():
            for value in values:
                with self.subTest(argument=name, value=type(value).__name__):
                    self.refused(INVALID, **{"evidence": items, name: value})
                    if name != "policies":
                        window_arguments = {"local_date": D, "evidence": items, name: value}
                        self.refused(INVALID, evidence_window, **window_arguments)
        # A bad item is found anywhere in a large window.
        many, many_policies = max(generated_windows(), key=lambda window: len(window[0]))
        self.assertEqual(len(many), 40)
        self.refused(INVALID, evidence=evidence(many) + [dataclasses.replace(evidence_of(Rec(999)), job_failed=None)],
                     policies=many_policies)
        # The edges of each domain are accepted: large identities, a one-date policy, and open policies.
        self.derived([Rec(2**64 + 1), Rec(2**70, "2026-01-15T08:00:00Z", status="quarantine")])
        self.derived(recs, (policy(2**63, D, D, ORIGIN_A),))
        self.derived(recs, (policy(7, None, None, ORIGIN_A),))

    def test_revision_bytes_must_match_their_item(self) -> None:
        recs = [Rec(1, "2026-01-15T07:15:00Z"), Rec(2, "2026-01-15T08:00:00Z", status="quarantine",
                                                     newer_selection=True),
                Rec(3, "2026-01-15T06:00:00Z", status="conflict"), Rec(4, "2026-01-15T05:00:00Z",
                                                                       status="failed-revision")]
        items = evidence(recs)
        self.derived(recs)

        def setter(*path_and_value):
            *path, key, value = path_and_value

            def change(header):
                for part in path:
                    header = header[part]
                if value is KeyError:
                    del header[key]
                else:
                    header[key] = value
            return change

        header_changes = {
            "record_type": setter("record_type", "steps"),
            "body_schema version": setter("body_schema", {"body_version": 2, "record_type": "weight"}),
            "body_schema type": setter("body_schema", {"body_version": 1, "record_type": "steps"}),
            "body_schema missing": setter("body_schema", KeyError),
            "record_id": setter("record_id", "999"),
            "record_id missing": setter("record_id", KeyError),
            "source_system_kind": setter("source_system_kind", "synthetic-kind"),
            "origin": setter("origin", ORIGIN_B),
            "origin missing": setter("origin", KeyError),
            "processor_version": setter("processor_version", "interpret-weight@2"),
            "policy_identity": setter("policy_identity", FALLBACK),
            "body_sha256": setter("body_sha256", "0" * 64),
            "time shape": setter("time", "shape", "interval"),
            "time missing": setter("time", KeyError),
            "time not an object": setter("time", "2026-01-15T07:15:00Z"),
            "start missing": setter("time", "start", KeyError),
            "local_date missing": setter("time", "start", "local_date", KeyError),
            "local_date invalid": setter("time", "start", "local_date", "2026-02-30"),
            "local_date not text": setter("time", "start", "local_date", 20260115),
            "instant missing": setter("time", "start", "instant", KeyError),
            "instant invalid": setter("time", "start", "instant", "not-an-instant"),
            "instant one fraction digit": setter("time", "start", "instant", "2026-01-15T07:15:00.5Z"),
            "instant with an offset": setter("time", "start", "instant", "2026-01-15T07:15:00+00:00"),
        }
        for index in range(len(items)):
            for name, change in header_changes.items():
                with self.subTest(record=items[index].record_id, header=name):
                    changed = header_edit(items[index], change)
                    self.refused(INVALID, evidence=items[:index] + [changed] + items[index + 1:])
        # The current revision must name the item's selection; a last revision of an older selection need not.
        for index in (0, 3):
            with self.subTest(selection=items[index].record_id):
                changed = header_edit(items[index], setter("selection_id", "999"))
                self.refused(INVALID, evidence=items[:index] + [changed] + items[index + 1:])
        self.assertNotEqual(items[1].selection_id, json.loads(items[1].last_revision.revision.header_bytes)["selection_id"])
        self.assertNotEqual(items[2].selection_id, json.loads(items[2].last_revision.revision.header_bytes)["selection_id"])
        header = items[0].last_revision.revision.header_bytes
        not_json = {
            "empty": b"",
            "array": b"[]",
            "truncated": header[:-1],
            "trailing": header + b"x",
            "invalid UTF-8": header[:-1] + b"\xff}",
            "duplicate key": b'{"origin":"' + ORIGIN_B.encode() + b'",' + header[1:],
            "NaN": header[:-1] + b',"zz":NaN}',
            "text": json.dumps(header.decode()).encode(),
        }
        for name, data in not_json.items():
            for index in (0, 1):
                with self.subTest(header=name, record=items[index].record_id):
                    changed = with_revision_bytes(items[index], header=data)
                    self.refused(INVALID, evidence=items[:index] + [changed] + items[index + 1:])
        bodies = {
            "extra key": b'{"origin":"org.synthetic.scale","weight_grams":72500.5}',
            "empty object": b"{}",
            "text mass": b'{"weight_grams":"72500.5"}',
            "boolean mass": b'{"weight_grams":true}',
            "null mass": b'{"weight_grams":null}',
            "list mass": b'{"weight_grams":[72500.5]}',
            "object mass": b'{"weight_grams":{"value":72500.5}}',
            "array": b"[72500.5]",
            "number": b"72500.5",
            "NaN": b'{"weight_grams":NaN}',
            "Infinity": b'{"weight_grams":Infinity}',
            "duplicate key": b'{"weight_grams":72500.5,"weight_grams":72500.5}',
            "invalid UTF-8": b'{"weight_grams":72500.5,"\xff":1}',
            "other key": b'{"mass_grams":72500.5}',
        }
        for name, data in bodies.items():
            for index in (0, 1):
                with self.subTest(body=name, record=items[index].record_id):
                    changed = body_edit(items[index], data)
                    self.refused(INVALID, evidence=items[:index] + [changed] + items[index + 1:])
        # A body digest that matches a correct body is accepted, whatever the header's other fields hold.
        self.derived(recs)

    def test_repeated_record_or_policy_is_refused(self) -> None:
        recs = [Rec(1), Rec(2, "2026-01-15T08:00:00Z", status="quarantine")]
        items = evidence(recs)
        self.derived(recs)
        for other in (items[0], dataclasses.replace(items[0]), evidence_of(Rec(1, "2026-01-15T09:00:00Z")),
                      evidence_of(Rec(1, "2026-01-15T09:00:00Z", origin=ORIGIN_B)), evidence_of(Rec(1, status="conflict")),
                      evidence_of(Rec(1, "2026-01-16T07:00:00Z", status="unmodeled"))):
            with self.subTest(other=repr(other)):
                self.refused(INVALID, evidence=items + [other])
                self.refused(INVALID, evidence=[other] + items)
        one = policy(5, None, D, ORIGIN_A)
        for other in (one, dataclasses.replace(one), policy(5, D + timedelta(days=1), None, ORIGIN_A),
                      policy(5, D + timedelta(days=10), None, ORIGIN_B)):
            with self.subTest(policy=repr(other)):
                self.refused(INVALID, evidence=items, policies=(one, other))
                self.refused(INVALID, evidence=[], policies=[other, one])
        # Distinct records and distinct policies are accepted.
        self.derived(recs + [Rec(3, "2026-01-15T10:00:00Z")], (one, policy(6, D + timedelta(days=1), None, ORIGIN_A)))

    def test_overlapping_policies_are_refused(self) -> None:
        recs = [Rec(1), Rec(2, "2026-01-16T07:00:00Z")]
        day = timedelta(days=1)
        overlapping = (
            (policy(1, None, D, ORIGIN_A), policy(2, D, None, ORIGIN_A)),
            (policy(1, None, None, ORIGIN_A), policy(2, None, None, ORIGIN_B)),
            (policy(1, D - day, D + day, ORIGIN_A), policy(2, D + day, D + day, ORIGIN_B)),
            (policy(1, D + 2 * day, None, ORIGIN_A), policy(2, None, D + 2 * day, ORIGIN_A)),
            (policy(1, D - 2 * day, D - 2 * day, ORIGIN_A), policy(2, None, D - 2 * day, ORIGIN_A, ORIGIN_B)),
            (policy(1, D, D, ORIGIN_A), policy(2, D - day, D + day, ORIGIN_A)),
        )
        for pair in overlapping:
            with self.subTest(pair=repr(pair)):
                self.refused(INVALID, evidence=evidence(recs), policies=pair)
                self.refused(INVALID, evidence=evidence(recs), policies=pair[::-1])
                self.refused(INVALID, evidence=[], policies=pair)
        # Policies that meet but do not share a date are accepted, and each date has its own.
        for pair in ((policy(1, None, D, ORIGIN_A), policy(2, D + day, None, ORIGIN_A)),
                     (policy(1, D - 2 * day, D - day, ORIGIN_B), policy(2, D, D, ORIGIN_A),
                      policy(3, D + day, D + 2 * day, ORIGIN_A, ORIGIN_B))):
            with self.subTest(accepted=repr(pair)):
                self.derived(recs, pair)

    def test_item_outside_the_window_is_refused(self) -> None:
        inside = [Rec(1, "2026-01-13T12:00:00Z"), Rec(2, "2026-01-17T12:00:00Z"), Rec(3, "2026-01-15T12:00:00Z")]
        self.derived(inside)
        for status in ("usable", "conflict", "failed", "failed-revision", "quarantine", "policy-pending", "unmodeled",
                       "pending"):
            for instant, offset in (("2026-01-12T12:00:00Z", "+00:00"), ("2026-01-18T12:00:00Z", "+00:00"),
                                    ("2026-01-13T02:00:00Z", "-05:00"), ("2026-01-17T23:00:00Z", "+01:00")):
                with self.subTest(status=status, instant=instant, offset=offset):
                    outside = Rec(9, instant, offset=offset, status=status)
                    self.assertFalse(window_of(D)[0] <= outside.date <= window_of(D)[1])
                    self.refused(INVALID, evidence=evidence(inside + [outside]))
                    self.refused(INVALID, evidence=evidence([outside]))
        # A local date the header gives, not the instant, is what the window checks.
        self.refused(INVALID, evidence=evidence([Rec(9, "2026-01-15T12:00:00Z", placed_on=date(2026, 1, 18))]))
        self.derived([Rec(9, "2026-01-19T12:00:00Z", placed_on=date(2026, 1, 17))])
        # At the calendar's edges the window is clamped.
        first = date(1, 1, 1)
        self.derived([Rec(1, "0001-01-01T00:00:00Z"), Rec(2, "0001-01-03T23:59:59.999999999Z")], day=first)
        self.refused(INVALID, local_date=first, evidence=evidence([Rec(2, "0001-01-04T00:00:00Z")]))
        last = date(9999, 12, 31)
        self.derived([Rec(1, "9999-12-31T23:59:59.999999999Z"), Rec(2, "9999-12-29T00:00:00Z")], day=last)
        self.refused(INVALID, local_date=last, evidence=evidence([Rec(2, "9999-12-28T23:59:59.999999999Z")]))

    def test_revision_outcome_must_be_the_last_revision(self) -> None:
        recs = [Rec(1), Rec(2, "2026-01-15T08:00:00Z", status="failed-revision")]
        items = evidence(recs)
        self.derived(recs)
        for index in (0, 1):
            item = items[index]
            other = evidence_of(Rec(item.record_id, "2026-01-15T09:00:00Z", status=recs[index].status)).last_revision
            mismatched = (
                dataclasses.replace(item.outcome, outcome_id=item.outcome.outcome_id + 50),
                dataclasses.replace(other, outcome_id=item.outcome.outcome_id),
                dataclasses.replace(item.outcome, policy_identity=FALLBACK),
                other,
            )
            for number, outcome in enumerate(mismatched):
                with self.subTest(record=item.record_id, case=number):
                    self.refused(INVALID, evidence=items[:index] + [dataclasses.replace(item, outcome=outcome)]
                                 + items[index + 1:])
        # An equal copy is the last revision (settles: equality, not identity).
        copies = [dataclasses.replace(item, outcome=dataclasses.replace(item.outcome,
                                                                        revision=dataclasses.replace(item.outcome.revision)))
                  for item in items]
        self.assertIsNot(copies[0].outcome, copies[0].last_revision)
        self.derived(recs, given=copies)

    def test_refused_positions_are_input_invalid(self) -> None:
        receipt = datetime(2026, 1, 17, 22, tzinfo=UTC)
        later = receipt + timedelta(seconds=3)
        refused = {
            "empty": (),
            "none": None,
            "not a position": (("installation-a", 41, receipt, later),),
            "repeated installation": (DeliveryPosition("installation-a", 41, receipt, later),
                                      DeliveryPosition("installation-a", 42, receipt, later)),
            "processed before receipt": (DeliveryPosition("installation-a", 41, later, receipt),),
            "naive time": (DeliveryPosition("installation-a", 41, datetime(2026, 1, 17, 22), later),),
            "sequence zero": (DeliveryPosition("installation-a", 0, receipt, later),),
            "sequence bool": (DeliveryPosition("installation-a", True, receipt, later),),
            "empty installation": (DeliveryPosition("", 41, receipt, later),),
            "installation not text": (DeliveryPosition(7, 41, receipt, later),),
        }
        days = {
            "value": [Rec(1), Rec(2, "2026-01-15T08:00:00Z")],
            "missing": [],
            "neighbours only": [Rec(1, "2026-01-16T07:00:00Z")],
            "no value": [Rec(1, status="quarantine")],
            "pending": [Rec(1), Rec(2, status="pending")],
            "selection-unresolved": [Rec(1), Rec(2, "2026-01-15T08:00:00Z", origin=ORIGIN_B)],
        }
        for name, positions in refused.items():
            for day_name, recs in days.items():
                with self.subTest(positions=name, day=day_name):
                    self.refused(INVALID, evidence=evidence(recs), positions=positions)
        for day_name, recs in days.items():
            if day_name != "pending":
                with self.subTest(accepted=day_name):
                    self.derived(recs, positions=(DeliveryPosition("installation-b", 2, receipt, receipt),) + POSITIONS)

    def test_evidence_window_is_exact(self) -> None:
        items = evidence([Rec(1), Rec(2, "2026-01-13T07:00:00Z", status="pending"),
                          Rec(3, "2026-01-17T07:00:00Z", status="conflict")])
        for day in (D, date(2024, 2, 29), date(2026, 3, 1), date(1, 1, 3), date(9999, 12, 29)):
            with self.subTest(day=day.isoformat()):
                expected = (day - timedelta(days=WINDOW_DAYS), day + timedelta(days=WINDOW_DAYS))
                # The evidence, including a record still being processed, does not change the window.
                givens = ([], (), iter(()))
                if day == D:
                    givens += (items, iter(items), (item for item in items), frozenset(items[:1]))
                for given in givens:
                    window = evidence_window(local_date=day, evidence=given)
                    self.assertEqual(window, expected)
                    self.assertIs(type(window), tuple)
                    self.assertEqual([type(value) for value in window], [date, date])
        for day, expected in ((date(1, 1, 1), (date(1, 1, 1), date(1, 1, 3))),
                              (date(1, 1, 2), (date(1, 1, 1), date(1, 1, 4))),
                              (date(9999, 12, 31), (date(9999, 12, 29), date(9999, 12, 31))),
                              (date(9999, 12, 30), (date(9999, 12, 28), date(9999, 12, 31)))):
            with self.subTest(edge=day.isoformat()):
                self.assertEqual(evidence_window(local_date=day, evidence=()), expected)
        for value in (datetime(2026, 1, 15), "2026-01-15", None):
            with self.subTest(local_date=repr(value)):
                self.refused(INVALID, evidence_window, local_date=value, evidence=())
        # The window is the one derive_weight_series checks against.
        lo, hi = evidence_window(local_date=D, evidence=())
        self.derived([Rec(1, f"{lo.isoformat()}T00:00:00Z"), Rec(2, f"{hi.isoformat()}T23:59:59Z")])
        self.refused(INVALID, evidence=evidence([Rec(1, f"{(lo - timedelta(days=1)).isoformat()}T23:59:59Z")]))
        self.refused(INVALID, evidence=evidence([Rec(1, f"{(hi + timedelta(days=1)).isoformat()}T00:00:00Z")]))


# ---- R5 ----

class R5ProcessorAndPending(Checks):
    def test_only_interpret_weight_1_is_supported(self) -> None:
        recs = [Rec(1), Rec(2, "2026-01-15T08:00:00Z", status="quarantine")]
        items = evidence(recs)
        for version in ("interpret-weight@2", "interpret-weight@0", "interpret-heart-rate@1",
                        "interpret-source-projection@1", "derive-weight-series@1", "", "interpret-weight@1 "):
            with self.subTest(version=version):
                for given in (items, [], evidence([Rec(3, status="pending")]),
                              items + [dataclasses.replace(items[0], record_id=0)],
                              items + [header_edit(evidence_of(Rec(4)), lambda v: v.__setitem__("origin", ORIGIN_B))],
                              items + [evidence_of(Rec(5, "2026-01-19T07:00:00Z"))]):
                    self.refused(UNSUPPORTED, processor_version=version, evidence=given)
        self.assertEqual(next(item["outcome"] for item in CONTRACT["named_failures"] if item["name"] == UNSUPPORTED),
                         "refusal")
        # Under the supported version, every outcome and revision must carry it.
        other = "interpret-weight@2"
        current = items[0]
        moved = header_edit(current, lambda v: v.__setitem__("processor_version", other))
        outcome = dataclasses.replace(moved.last_revision, processor_version=other)
        self.refused(INVALID, evidence=[dataclasses.replace(moved, outcome=outcome, last_revision=outcome), items[1]])
        quarantine = dataclasses.replace(items[1], outcome=dataclasses.replace(items[1].outcome, processor_version=other))
        self.refused(INVALID, evidence=[current, quarantine])
        moved_last = header_edit(items[1], lambda v: v.__setitem__("processor_version", other))
        self.refused(INVALID, evidence=[current, dataclasses.replace(
            moved_last, last_revision=dataclasses.replace(moved_last.last_revision, processor_version=other))])
        self.derived(recs)

    def test_unsettled_record_is_evidence_pending(self) -> None:
        self.assertEqual(next(item["outcome"] for item in CONTRACT["named_failures"] if item["name"] == PENDING),
                         "retryable")
        value_day = [Rec(1), Rec(2, "2026-01-15T08:00:00Z")]
        pending_records = (
            Rec(9, "2026-01-15T07:15:00Z", status="pending"),
            Rec(9, "2026-01-13T07:15:00Z", status="pending"),
            Rec(9, "2026-01-17T07:15:00Z", status="pending"),
            Rec(9, "2026-01-15T07:15:00Z", origin=ORIGIN_B, status="pending"),
        )
        for pending in pending_records:
            with self.subTest(date=pending.date.isoformat(), origin=pending.origin):
                self.refused(PENDING, evidence=evidence(value_day + [pending]))
                self.refused(PENDING, evidence=evidence([pending]))
                # Every item in the window is waited for, including one whose origin the policy excludes.
                self.refused(PENDING, evidence=evidence(value_day + [pending]),
                             policies=(policy(4, None, None, ORIGIN_A),))
        # A generated window with one more record still being processed.
        for recs, policies in generated_windows()[:10]:
            self.refused(PENDING, evidence=evidence(recs + [Rec(999, "2026-01-16T12:00:00Z", status="pending")]),
                         policies=policies)
        # A Source Conflict and a failed job are standings, not pending.
        self.derived(value_day + [Rec(3, status="conflict"), Rec(4, "2026-01-15T09:00:00Z", status="failed")])
        # Faults in the caller's input are reported before waiting (settles), and an unsupported processor first.
        pending = evidence_of(pending_records[0])
        self.refused(INVALID, evidence=evidence(value_day) + [pending, dataclasses.replace(evidence_of(Rec(5)),
                                                                                         origin="")])
        self.refused(INVALID, evidence=evidence(value_day) + [pending], positions=())
        self.refused(INVALID, evidence=evidence(value_day) + [pending],
                     policies=(policy(1, None, D, ORIGIN_A), policy(2, D, None, ORIGIN_A)))
        self.refused(INVALID, evidence=evidence(value_day) + [pending, evidence_of(Rec(5, "2026-01-19T07:00:00Z"))])
        self.refused(UNSUPPORTED, evidence=evidence(value_day) + [pending], processor_version="interpret-weight@2")


# ---- R6 ----

class R6PlacingRecords(Checks):
    def test_record_belongs_to_its_revision_local_date(self) -> None:
        # One instant, 23:30 UTC on the 15th, is on the 15th at +00:00 and on the 16th at +01:00.
        recs = [Rec(1, "2026-01-15T23:30:00Z"), Rec(2, "2026-01-15T23:30:00Z", "72610", offset="+01:00"),
                Rec(3, "2026-01-16T03:00:00Z", offset="-05:00"), Rec(4, "2026-01-15T20:00:00Z", offset="+05:30")]
        summary, _ = self.derived(recs)
        self.assertEqual(self.standings(summary), {1: "unresolved", 3: "contributing"})
        neighbour, _ = self.derived(recs, day=D + timedelta(days=1))
        self.assertEqual(self.standings(neighbour), {2: "unresolved", 4: "contributing"})
        # The unit reads the local date from the header and does not recompute it from the instant and offset.
        placed = [Rec(5, "2026-01-16T07:00:00Z", placed_on=D), Rec(6, "2026-01-15T07:00:00Z",
                                                                   placed_on=D + timedelta(days=1))]
        summary, _ = self.derived(placed)
        self.assertEqual(self.standings(summary), {5: "contributing"})

    def test_non_revision_records_are_placed_by_last_revision(self) -> None:
        for status in ("conflict", "conflict-failed", "failed", "failed-revision", "failed-quarantine", "quarantine",
                       "policy-pending", "unmodeled"):
            with self.subTest(status=status):
                on_day = Rec(1, "2026-01-15T07:00:00Z", status=status, newer_selection=True)
                next_day = Rec(2, "2026-01-15T23:30:00Z", status=status, offset="+01:00")
                summary, _ = self.derived([on_day, next_day, Rec(3, "2026-01-15T09:00:00Z")])
                self.assertEqual(set(self.standings(summary)), {1, 3})
                neighbour, _ = self.derived([on_day, next_day], day=D + timedelta(days=1))
                self.assertEqual(set(self.standings(neighbour)), {2})

    def test_neighbour_dates_are_not_attributed(self) -> None:
        recs = [Rec(k + 1, f"2026-01-{13 + k}T07:15:00Z", status=status)
                for k, status in enumerate(("usable", "quarantine", "usable", "conflict", "usable"))]
        summary, _ = self.derived(recs)
        self.assertEqual(self.standings(summary), {3: "contributing"})
        neighbours = [rec for rec in recs if rec.record_id != 3]
        summary, _ = self.derived(neighbours)
        self.assertEqual(json.loads(summary.header_bytes)["primary_state"], "missing")
        self.assertIsNone(summary.body_bytes)
        for rec in recs:
            with self.subTest(day=rec.date.isoformat()):
                lo, hi = window_of(rec.date)
                summary, _ = self.derived([other for other in recs if lo <= other.date <= hi], day=rec.date)
                self.assertEqual(set(self.standings(summary)), {rec.record_id})

    def test_inferred_attribution_reaches_the_header(self) -> None:
        cases = {
            "contributing": ([Rec(1, offset=None), Rec(2, "2026-01-15T08:00:00Z")], True),
            "tied": ([Rec(1, offset=None), Rec(2, "2026-01-15T07:15:00Z", "72610"), Rec(3, "2026-01-15T09:00:00Z")],
                     False),
            "quarantined": ([Rec(1, status="quarantine", outcome_identity=FALLBACK), Rec(2, "2026-01-15T08:00:00Z")],
                            False),
            "experienced": ([Rec(1, offset="+05:30"), Rec(2, "2026-01-15T08:00:00Z", offset="-05:00")], False),
            "vector": ([vector_rec("weight-minimal", 77), vector_rec("weight-maximal", 78)], True),
        }
        for name, (recs, inferred) in cases.items():
            with self.subTest(name):
                summary, expected = self.derived(recs)
                header = json.loads(summary.header_bytes)
                self.assertEqual("inferred-attribution" in header["evidence_conditions"], inferred)
                fallback = any(rec.offset is None or rec.outcome_identity != "none" for rec in recs)
                self.assertEqual(header["fallback_timezone_identities"], [FALLBACK] if fallback else [])


# ---- R7 ----

class R7SourceSelection(Checks):
    def test_policy_admits_only_its_origins(self) -> None:
        recs = [Rec(1, "2026-01-15T07:15:00Z"), Rec(2, "2026-01-15T07:15:00Z", "72610", origin=ORIGIN_B),
                Rec(3, "2026-01-15T08:00:00Z", origin=ORIGIN_B), Rec(4, "2026-01-15T06:00:00Z")]
        for admitted, kept in ((ORIGIN_A, {1, 4}), (ORIGIN_B, {2, 3})):
            with self.subTest(admitted=admitted):
                summary, expected = self.derived(recs, (policy(8, None, None, admitted),))
                self.assertEqual(self.standings(summary), dict.fromkeys(kept, "contributing"))
                self.assertEqual(expected.state, "measured")
                self.assertEqual(json.loads(summary.header_bytes)["source_selection_policy"], "8")
        # An origin pair is matched whole: the policy's source-system kind must match too.
        other_kind = SelectionPolicy(8, None, None, ((OTHER_KIND, ORIGIN_A),))
        summary, _ = self.derived(recs[:1], (other_kind,))
        self.assertEqual(json.loads(summary.evidence_bytes)["evidence"], [])
        mixed = [Rec(1, "2026-01-15T07:15:00Z"), Rec(5, "2026-01-15T07:15:00Z", "72610", kind=OTHER_KIND)]
        for admitted, kept in ((HC, 1), (OTHER_KIND, 5)):
            with self.subTest(kind=admitted):
                summary, expected = self.derived(mixed, (SelectionPolicy(8, None, None, ((admitted, ORIGIN_A),)),))
                self.assertEqual(self.standings(summary), {kept: "contributing"})
                self.assertEqual(expected.state, "measured")

    def test_excluded_records_are_not_attributed(self) -> None:
        excluded = [Rec(k + 2, f"2026-01-15T0{k}:30:00Z", origin=ORIGIN_B, status=status)
                    for k, status in enumerate(("usable", "conflict", "failed", "quarantine", "policy-pending",
                                                "unmodeled", "failed-revision", "conflict-failed"))]
        only = (policy(6, None, None, ORIGIN_A),)
        summary, expected = self.derived([Rec(1, "2026-01-15T09:00:00Z")] + excluded, only)
        self.assertEqual(self.standings(summary), {1: "contributing"})
        self.assertEqual(expected.state, "measured")
        summary, expected = self.derived(excluded, only)
        self.assertEqual((expected.state, self.standings(summary)), ("missing", {}))
        self.assertEqual(json.loads(summary.header_bytes)["source_selection_policy"], "6")
        # An excluded record takes no part in resolution: its equal-time value makes no tie, here or next door.
        tie_bait = [Rec(1, "2026-01-15T07:15:00Z"), Rec(2, "2026-01-15T07:15:00Z", "72610", origin=ORIGIN_B),
                    Rec(3, "2026-01-15T07:15:00Z", "72499.99", origin=ORIGIN_B, offset="-12:00")]
        summary, expected = self.derived(tie_bait, (policy(6, None, D, ORIGIN_A), policy(7, D + timedelta(days=1), None,
                                                                                     ORIGIN_A)))
        self.assertEqual(self.standings(summary), {1: "contributing"})
        self.assertEqual(expected.eligible, (Observation(1, 0, HC, ORIGIN_A, epoch_ns("2026-01-15T07:15:00Z"), 72500.5),))

    def test_single_origin_contributes_without_policy(self) -> None:
        recs = [Rec(1, "2026-01-15T06:00:00Z"), Rec(2, "2026-01-15T07:15:00Z", "72610"),
                Rec(3, "2026-01-15T07:15:00.000Z", "72610")]
        summary, expected = self.derived(recs)
        self.assertEqual(self.standings(summary), dict.fromkeys((1, 2, 3), "contributing"))
        self.assertEqual((expected.state, expected.policy), ("measured", None))
        # A policy on other dates leaves this date without one.
        self.derived(recs, (policy(4, None, D - timedelta(days=1), ORIGIN_B), policy(5, D + timedelta(days=1), None,
                                                                                ORIGIN_B)))
        summary, _ = self.derived([vector_rec("weight-maximal", 78), vector_rec("weight-other-context", 97)])
        self.assertEqual(self.standings(summary), {78: "contributing", 97: "contributing"})

    def test_several_origins_without_policy_are_unresolved(self) -> None:
        recs = [Rec(1, "2026-01-15T07:15:00Z"), Rec(2, "2026-01-15T07:15:00Z", origin=ORIGIN_B),
                Rec(3, "2026-01-15T08:00:00Z", origin=ORIGIN_C), Rec(4, "2026-01-15T06:00:00Z", status="quarantine"),
                Rec(5, "2026-01-15T05:00:00Z", origin=ORIGIN_B, status="conflict")]
        summary, expected = self.derived(recs)
        self.assertEqual(self.standings(summary), {1: "unresolved", 2: "unresolved", 3: "unresolved",
                                                   4: "quarantined", 5: "in-conflict"})
        header = json.loads(summary.header_bytes)
        self.assertEqual(header["primary_state"], "quarantined")
        self.assertIn("selection-unresolved", header["evidence_conditions"])
        # Equal values from two origins neither group nor contribute; nothing is eligible.
        self.assertNotIn("duplicate-grouped", header["evidence_conditions"])
        self.assertEqual(expected.eligible, ())
        self.assertIsNone(summary.body_bytes)
        summary, expected = self.derived(recs[:3])
        self.assertEqual((expected.state, expected.conditions), ("unresolved", ("selection-unresolved",)))
        # An origin is the source-system kind and the origin together: one origin string under two kinds is two
        # origins, and the same pair twice is one.
        two_kinds = [Rec(1, "2026-01-15T07:15:00Z"), Rec(2, "2026-01-15T08:00:00Z", kind=OTHER_KIND)]
        summary, expected = self.derived(two_kinds)
        self.assertEqual(self.standings(summary), {1: "unresolved", 2: "unresolved"})
        self.assertEqual((expected.state, expected.conditions), ("unresolved", ("selection-unresolved",)))
        self.assertIsNone(summary.body_bytes)
        for kind in (HC, OTHER_KIND):
            with self.subTest(same_pair=kind):
                same = [dataclasses.replace(rec, kind=kind) for rec in two_kinds]
                summary, expected = self.derived(same)
                self.assertEqual(self.standings(summary), {1: "contributing", 2: "contributing"})
                self.assertEqual((expected.state, expected.conditions), ("measured", ()))
        # Each date counts its own origins: two single-origin dates still resolve, and their tie reaches both.
        neighbour = [Rec(6, "2026-01-15T23:30:00Z", offset="+01:00"),
                     Rec(7, "2026-01-15T23:30:00Z", "72610", origin=ORIGIN_C)]
        summary, _ = self.derived(neighbour, day=D + timedelta(days=1))
        self.assertEqual(self.standings(summary), {6: "unresolved"})

    def test_combining_policy_is_selection_unresolved(self) -> None:
        both = (policy(9, None, None, ORIGIN_A, ORIGIN_B),)
        recs = [Rec(1, "2026-01-15T07:15:00Z"), Rec(2, "2026-01-15T08:00:00Z", origin=ORIGIN_B),
                Rec(3, "2026-01-15T09:00:00Z", origin=ORIGIN_C), Rec(4, "2026-01-15T06:00:00Z", status="quarantine"),
                Rec(5, "2026-01-15T05:00:00Z", origin=ORIGIN_B, status="unmodeled")]
        summary, expected = self.derived(recs, both)
        self.assertEqual(self.standings(summary), {1: "unresolved", 2: "unresolved", 4: "quarantined",
                                                   5: "unresolved"})
        header = json.loads(summary.header_bytes)
        self.assertEqual(header["source_selection_policy"], "9")
        self.assertEqual((header["primary_state"], header["evidence_conditions"]), ("quarantined",
                                                                                     ["selection-unresolved"]))
        self.assertEqual(expected.eligible, ())
        # The policy, not the day's evidence, is what is not supported: one listed origin present is still unresolved.
        summary, expected = self.derived([Rec(1, "2026-01-15T07:15:00Z"), Rec(6, "2026-01-15T07:30:00Z")], both)
        self.assertEqual(self.standings(summary), {1: "unresolved", 6: "unresolved"})
        self.assertEqual((expected.state, expected.conditions), ("unresolved", ("selection-unresolved",)))
        # A combining policy on a neighbouring date makes its records ineligible there, so they tie with nothing.
        recs = [Rec(1, "2026-01-15T23:30:00Z"), Rec(2, "2026-01-15T23:30:00Z", "72610", offset="+01:00")]
        summary, expected = self.derived(recs, (policy(1, None, D, ORIGIN_A), policy(2, D + timedelta(days=1), None,
                                                                                    ORIGIN_A, ORIGIN_C)))
        self.assertEqual(self.standings(summary), {1: "contributing"})
        self.assertEqual(expected.state, "measured")
        # Without a value on the day, no body is built.
        self.assertIsNone(self.derived([Rec(1)], both)[0].body_bytes)

    def test_origin_count_ignores_records_without_a_usable_revision(self) -> None:
        for status in ("conflict", "conflict-failed", "failed", "failed-revision", "failed-quarantine", "quarantine",
                       "policy-pending", "unmodeled"):
            with self.subTest(status=status):
                recs = [Rec(1, "2026-01-15T07:15:00Z"), Rec(2, "2026-01-15T08:00:00Z", origin=ORIGIN_B, status=status),
                        Rec(3, "2026-01-15T06:00:00Z", origin=ORIGIN_C, status=status)]
                summary, expected = self.derived(recs)
                self.assertEqual(self.standings(summary)[1], "contributing")
                self.assertNotIn("selection-unresolved", expected.conditions)
                self.assertEqual(expected.state, "partial")
                # A neighbouring date's usable record of another origin does not count either.
                summary, _ = self.derived(recs[:1] + [Rec(4, "2026-01-16T07:15:00Z", origin=ORIGIN_B)])
                self.assertEqual(self.standings(summary), {1: "contributing"})

    def test_each_date_uses_its_own_policy(self) -> None:
        policies = (policy(11, None, D, ORIGIN_A), policy(12, D + timedelta(days=1), None, ORIGIN_B))
        recs = [Rec(1, "2026-01-15T23:30:00Z"), Rec(2, "2026-01-15T23:30:00Z", "72610", origin=ORIGIN_B,
                                                    offset="+01:00"),
                Rec(3, "2026-01-15T23:30:00Z", "72499.99", offset="+01:00"),
                Rec(4, "2026-01-15T20:00:00Z", origin=ORIGIN_B), Rec(5, "2026-01-16T12:00:00Z", origin=ORIGIN_B)]
        summary, expected = self.derived(recs, policies)
        # Record 2 is admitted on the 16th and ties with record 1 across midnight; record 3 is excluded there.
        self.assertEqual(self.standings(summary), {1: "unresolved"})
        self.assertEqual(expected.conditions, ("equal-time-conflict",))
        neighbour, _ = self.derived(recs, policies, day=D + timedelta(days=1))
        self.assertEqual(self.standings(neighbour), {2: "unresolved", 5: "contributing"})
        self.assertEqual(json.loads(neighbour.header_bytes)["source_selection_policy"], "12")
        for recs_, policies_ in generated_windows():
            if len(policies_) == 2 and recs_:
                for day in (D - timedelta(days=1), D, D + timedelta(days=1)):
                    self.derived([rec for rec in recs_ if window_of(day)[0] <= rec.date <= window_of(day)[1]],
                                 policies_, day=day)

    def test_header_names_the_applicable_policy(self) -> None:
        recs = [Rec(1), Rec(2, "2026-01-15T08:00:00Z")]
        cases = (
            ((), None),
            ((policy(21, None, D - timedelta(days=1), ORIGIN_A),), None),
            ((policy(21, D + timedelta(days=1), None, ORIGIN_A),), None),
            ((policy(21, D, D, ORIGIN_A),), 21),
            ((policy(21, None, None, ORIGIN_B),), 21),
            ((policy(21, None, D - timedelta(days=1), ORIGIN_A), policy(1_000_000_000_007, D, None, ORIGIN_A, ORIGIN_C)),
             1_000_000_000_007),
            ((policy(21, D - timedelta(days=40), D + timedelta(days=40), ORIGIN_A),), 21),
        )
        for policies, expected_id in cases:
            with self.subTest(policies=repr(policies)):
                for day_recs in (recs, []):
                    summary, expected = self.derived(day_recs, policies)
                    self.assertEqual(expected.policy, expected_id)
                    self.assertEqual(summary.header.source_selection_policy, expected_id)


# ---- R8 ----

class R8EqualTime(Checks):
    def test_equal_instant_and_value_contribute_once(self) -> None:
        recs = [Rec(57, "2026-01-15T07:15:00Z"), Rec(41, "2026-01-15T07:15:00.000Z"),
                Rec(9, "2026-01-15T07:15:00.000000000Z"), Rec(40, "2026-01-15T06:02:11.500Z", "72610")]
        summary, expected = self.derived(recs)
        body = self.body(summary)
        self.assertEqual([point["record_ids"] for point in body["points"]], [["40"], ["9", "41", "57"]])
        self.assertEqual(body["latest"]["record_ids"], ["9", "41", "57"])
        self.assertEqual(self.standings(summary), dict.fromkeys((9, 40, 41, 57), "contributing"))
        # The vectors' two records at one instant with one mass are one point.
        summary, _ = self.derived([vector_rec("weight-maximal", 78), vector_rec("weight-other-context", 97),
                                   vector_rec("weight-minimal", 77)])
        self.assertEqual([point["record_ids"] for point in self.body(summary)["points"]], [["77"], ["78", "97"]])

    def test_group_of_two_records_reports_duplicate_grouped(self) -> None:
        summary, expected = self.derived([Rec(1), Rec(2)])
        self.assertEqual((expected.state, expected.conditions), ("measured", ("duplicate-grouped",)))
        summary, expected = self.derived([Rec(1), Rec(2, "2026-01-15T07:15:00.000000001Z")])
        self.assertEqual((expected.state, expected.conditions), ("measured", ()))
        # A group whose other member is on the next date is, on this day, a single point.
        recs = [Rec(1, "2026-01-15T23:30:00Z"), Rec(2, "2026-01-15T23:30:00Z", offset="+01:00")]
        summary, expected = self.derived(recs)
        self.assertEqual((expected.conditions, self.body(summary)["points"][0]["record_ids"]), ((), ["1"]))
        self.assertTrue(expected.grouped_across_dates)
        summary, expected = self.derived(recs + [Rec(3, "2026-01-15T23:30:00.000Z")])
        self.assertEqual((expected.conditions, self.body(summary)["points"][0]["record_ids"]),
                         (("duplicate-grouped",), ["1", "3"]))

    def test_tied_records_are_unresolved_with_equal_time_conflict(self) -> None:
        recs = [Rec(1, "2026-01-15T07:15:00Z"), Rec(2, "2026-01-15T07:15:00Z", "72499.99"),
                Rec(3, "2026-01-15T07:15:00.000Z"), Rec(4, "2026-01-15T06:00:00Z")]
        summary, expected = self.derived(recs)
        self.assertEqual(self.standings(summary), {1: "unresolved", 2: "unresolved", 3: "unresolved",
                                                   4: "contributing"})
        self.assertEqual((expected.state, expected.conditions), ("partial", ("equal-time-conflict",)))
        self.assertEqual(self.body(summary)["ties"], [{"instant": "2026-01-15T07:15:00.000000000Z",
                                                        "record_ids": ["1", "2", "3"]}])
        # One origin writing two values at one instant ties too.
        summary, expected = self.derived(recs[:2])
        self.assertEqual((expected.state, expected.conditions), ("unresolved", ("equal-time-conflict",)))
        self.assertIsNone(summary.body_bytes)

    def test_instant_shared_across_dates_is_resolved_once(self) -> None:
        agree = [Rec(1, "2026-01-15T23:30:00Z"), Rec(2, "2026-01-15T23:30:00.000Z", offset="+01:00")]
        disagree = [Rec(1, "2026-01-15T23:30:00Z"), Rec(2, "2026-01-15T23:30:00Z", "72610", offset="+01:00"),
                    Rec(3, "2026-01-16T09:00:00Z")]
        for name, recs, standing in (("agree", agree, "contributing"), ("disagree", disagree, "unresolved")):
            for day, record in ((D, 1), (D + timedelta(days=1), 2)):
                with self.subTest(name, day=day.isoformat()):
                    spy = Spy(duplicate_observation_contract.resolve)
                    with replaced(duplicate_observation_contract, "resolve", spy):
                        summary, expected = self.derived(recs, day=day)
                    self.assertEqual(self.standings(summary)[record], standing)
                    # One call resolves every eligible observation of the window.
                    self.assertEqual(len(spy.calls), 1)
                    given = list(spy.calls[0][0][0] if spy.calls[0][0] else spy.calls[0][1]["observations"])
                    self.assertEqual(sorted(given, key=lambda o: o.record_id), list(expected.eligible))
                    self.assertTrue(all(type(o.value) is float for o in given))
        # Two days apart, at the offsets' extremes, still one resolution.
        far = [Rec(1, "2026-01-15T11:00:00Z", offset="-12:00"), Rec(2, "2026-01-15T11:00:00Z", "72610", offset="+14:00")]
        self.assertEqual((far[0].date, far[1].date), (D - timedelta(days=1), D + timedelta(days=1)))
        for day, record in ((D - timedelta(days=1), 1), (D + timedelta(days=1), 2)):
            summary, _ = self.derived(far, day=day)
            self.assertEqual(self.standings(summary), {record: "unresolved"})

    def test_ineligible_observations_take_no_part(self) -> None:
        later = "2026-01-15T07:15:00Z"
        recs = [Rec(1, later)] + [Rec(k + 2, later, "72610", status=status)
                                  for k, status in enumerate(("conflict", "failed-revision", "failed-quarantine",
                                                              "quarantine", "policy-pending", "unmodeled"))]
        recs += [Rec(20, later, "72499.99", origin=ORIGIN_B), Rec(21, later, "72499.98", origin=ORIGIN_B,
                                                                  offset="+01:00")]
        policies = (policy(1, None, None, ORIGIN_A),)
        spy = Spy(duplicate_observation_contract.resolve)
        with replaced(duplicate_observation_contract, "resolve", spy):
            summary, expected = self.derived(recs, policies)
        self.assertEqual(self.standings(summary)[1], "contributing")
        self.assertEqual(len(spy.calls), 1)
        given = list(spy.calls[0][0][0] if spy.calls[0][0] else spy.calls[0][1]["observations"])
        self.assertEqual(given, [Observation(1, 0, HC, ORIGIN_A, epoch_ns(later), 72500.5)])
        # Observations of a date whose selection is unresolved are not eligible either.
        blocked = [Rec(1, "2026-01-15T23:30:00Z"), Rec(2, "2026-01-15T23:30:00Z", "72610", offset="+01:00"),
                   Rec(3, "2026-01-16T03:00:00Z", origin=ORIGIN_B, offset="+01:00")]
        summary, expected = self.derived(blocked)
        self.assertEqual(self.standings(summary), {1: "contributing"})
        for recs_, policies_ in generated_windows()[:30]:
            spy = Spy(duplicate_observation_contract.resolve)
            with replaced(duplicate_observation_contract, "resolve", spy):
                _, expected = self.derived(recs_, policies_)
            given = [o for args, kwargs in spy.calls for o in (args[0] if args else kwargs["observations"])]
            self.assertEqual(sorted(given, key=lambda o: o.record_id), list(expected.eligible))
            if expected.eligible:
                self.assertEqual(len(spy.calls), 1)


# ---- R9 ----

class R9Standings(Checks):
    def entry(self, summary: HealthSummary, record_id: int) -> dict:
        return next(e for e in json.loads(summary.evidence_bytes)["evidence"] if e["record_id"] == str(record_id))

    def test_source_conflict_is_in_conflict(self) -> None:
        for status in ("conflict", "conflict-failed"):
            with self.subTest(status=status):
                summary, expected = self.derived([Rec(1), Rec(2, "2026-01-15T08:00:00Z", status=status)])
                self.assertEqual(self.entry(summary, 2), {"record_id": "2", "selection_id": "204", "outcome_id": None,
                                                          "standing": "in-conflict", "processor_version": None,
                                                          "policy_identity": None})
                self.assertEqual((expected.state, expected.conditions), ("partial", ("source-conflict",)))
                summary, expected = self.derived([Rec(2, "2026-01-15T08:00:00Z", status=status)])
                self.assertEqual((expected.state, expected.conditions), ("unresolved", ("source-conflict",)))
                # A Source Conflict's last revision takes no part, and its origin does not count.
                summary, _ = self.derived([Rec(1), Rec(2, "2026-01-15T07:15:00Z", "72610", origin=ORIGIN_B,
                                                       status=status)])
                self.assertEqual(self.standings(summary), {1: "contributing", 2: "in-conflict"})

    def test_failed_job_is_failed_even_with_an_outcome(self) -> None:
        for status in ("failed", "failed-revision", "failed-quarantine"):
            with self.subTest(status=status):
                summary, expected = self.derived([Rec(1), Rec(2, "2026-01-15T07:15:00Z", "72610", status=status)])
                self.assertEqual(self.entry(summary, 2), {"record_id": "2", "selection_id": "204" if status == "failed"
                                                          else "203", "outcome_id": None, "standing": "failed",
                                                          "processor_version": PV, "policy_identity": None})
                self.assertEqual(self.standings(summary)[1], "contributing")
                self.assertEqual((expected.state, expected.conditions), ("partial", ()))
                summary, expected = self.derived([Rec(2, "2026-01-15T09:00:00Z", status=status),
                                                  Rec(3, "2026-01-15T08:00:00Z", status="quarantine")])
                self.assertEqual(expected.state, "failed")
                # Its older reading never moves latest.
                summary, _ = self.derived([Rec(1), Rec(2, "2026-01-15T09:00:00Z", status=status)])
                self.assertEqual(self.body(summary)["latest"]["record_ids"], ["1"])

    def test_policy_pending_and_quarantine_keep_their_outcome(self) -> None:
        for status, standing in (("quarantine", "quarantined"), ("policy-pending", "policy-pending")):
            for identity in ("none", FALLBACK):
                with self.subTest(status=status, identity=identity):
                    rec = Rec(2, "2026-01-15T09:00:00Z", status=status, outcome_identity=identity,
                              newer_selection=identity == "none")
                    summary, expected = self.derived([Rec(1), rec])
                    self.assertEqual(self.entry(summary, 2), {
                        "record_id": "2", "selection_id": "204" if identity == "none" else "203", "outcome_id": "202",
                        "standing": standing, "processor_version": PV, "policy_identity": identity})
                    self.assertEqual(expected.state, "partial")
                    self.assertEqual(self.body(summary)["latest"]["record_ids"], ["1"])
                    summary, expected = self.derived([rec])
                    self.assertEqual(expected.state, standing)
                    self.assertNotIn("inferred-attribution", expected.conditions)
        summary, expected = self.derived([Rec(1, status="quarantine"), Rec(2, "2026-01-15T08:00:00Z",
                                                                           status="policy-pending")])
        self.assertEqual(expected.state, "quarantined")

    def test_unmodeled_outcome_is_unresolved(self) -> None:
        rec = Rec(2, "2026-01-15T09:00:00Z", status="unmodeled")
        summary, expected = self.derived([rec])
        self.assertEqual(self.entry(summary, 2), {"record_id": "2", "selection_id": "203", "outcome_id": "202",
                                                  "standing": "unresolved", "processor_version": PV,
                                                  "policy_identity": "none"})
        self.assertEqual((expected.state, expected.conditions), ("unresolved", ()))
        summary, expected = self.derived([Rec(1), rec])
        self.assertEqual((expected.state, expected.conditions), ("partial", ()))
        self.assertEqual(self.body(summary)["latest"]["record_ids"], ["1"])
        summary, expected = self.derived([rec, Rec(3, status="policy-pending")])
        self.assertEqual(expected.state, "policy-pending")


# ---- R10 ----

class R10Latest(Checks):
    def test_latest_is_the_last_resolved_instant(self) -> None:
        recs = [Rec(1, "2026-01-15T07:15:00.000000001Z", "72610"), Rec(2, "2026-01-15T07:15:00Z"),
                Rec(3, "2026-01-15T06:02:11.500Z", "72499.99"), Rec(4, "2026-01-15T00:00:00Z", "81234.567")]
        summary, expected = self.derived(recs)
        body = self.body(summary)
        self.assertEqual(body["latest"], {"instant": "2026-01-15T07:15:00.000000001Z", "record_ids": ["1"],
                                          "weight_grams": 72610})
        self.assertEqual(body["latest"], body["points"][-1])
        # Local time order is not instant order: a record at +14:00 is later in the day but earlier in time.
        recs = [Rec(5, "2026-01-14T11:00:00Z", offset="+14:00"), Rec(6, "2026-01-15T10:00:00Z", "72610")]
        summary, _ = self.derived(recs)
        self.assertEqual(self.body(summary)["latest"]["record_ids"], ["6"])

    def test_tie_at_the_last_instant_withholds_latest(self) -> None:
        recs = [Rec(40, "2026-01-15T06:02:11.500Z", "72610"), Rec(41, "2026-01-15T07:15:00Z", "72500.5"),
                Rec(57, "2026-01-15T07:15:00Z", "72400")]
        summary, expected = self.derived(recs)
        body = self.body(summary)
        self.assertIsNone(body["latest"])
        self.assertEqual(body["points"], [{"instant": "2026-01-15T06:02:11.500000000Z", "record_ids": ["40"],
                                           "weight_grams": 72610}])
        self.assertEqual(body["ties"], [{"instant": "2026-01-15T07:15:00.000000000Z", "record_ids": ["41", "57"]}])
        self.assertEqual((expected.state, expected.conditions), ("partial", ("equal-time-conflict",)))
        self.assertEqual(decode_weight_series_body(summary).latest, None)
        # A last instant tied only through a record on the next date withholds latest too.
        recs = [Rec(1, "2026-01-15T06:00:00Z"), Rec(2, "2026-01-15T23:30:00Z"),
                Rec(3, "2026-01-15T23:30:00Z", "72610", offset="+01:00")]
        summary, _ = self.derived(recs)
        self.assertIsNone(self.body(summary)["latest"])
        self.assertEqual(self.body(summary)["ties"][0]["record_ids"], ["2"])

    def test_earlier_tie_leaves_latest(self) -> None:
        recs = [Rec(40, "2026-01-15T06:02:11.500Z", "72610"), Rec(42, "2026-01-15T06:02:11.500Z", "72611"),
                Rec(41, "2026-01-15T07:15:00Z")]
        summary, expected = self.derived(recs)
        body = self.body(summary)
        self.assertEqual(body["latest"]["record_ids"], ["41"])
        self.assertEqual(self.standings(summary), {40: "unresolved", 41: "contributing", 42: "unresolved"})
        self.assertEqual((expected.state, expected.conditions), ("partial", ("equal-time-conflict",)))

    def test_latest_group_lists_its_records(self) -> None:
        recs = [Rec(100, "2026-01-15T07:15:00Z"), Rec(9, "2026-01-15T07:15:00.000Z"), Rec(10, "2026-01-15T07:15:00Z"),
                Rec(2, "2026-01-15T06:00:00Z", "72610")]
        summary, _ = self.derived(recs)
        self.assertEqual(self.body(summary)["latest"], {"instant": "2026-01-15T07:15:00.000000000Z",
                                                        "record_ids": ["9", "10", "100"], "weight_grams": 72500.5})
        # A latest group with a member on the next date lists only the day's records.
        summary, _ = self.derived([Rec(5, "2026-01-15T23:30:00Z"), Rec(6, "2026-01-15T23:30:00Z", offset="+01:00"),
                                   Rec(7, "2026-01-15T23:30:00.000Z")])
        self.assertEqual(self.body(summary)["latest"]["record_ids"], ["5", "7"])

    def test_other_records_do_not_move_latest(self) -> None:
        base = [Rec(1, "2026-01-15T07:15:00Z")]
        later = "2026-01-15T22:00:00Z"
        others = {
            "quarantined": [Rec(2, later, status="quarantine")],
            "failed": [Rec(2, later, status="failed-revision")],
            "in conflict": [Rec(2, later, status="conflict")],
            "unmodeled": [Rec(2, later, status="unmodeled")],
            "excluded": [Rec(2, later, origin=ORIGIN_B)],
            "next date": [Rec(2, "2026-01-15T23:00:00Z", offset="+01:00"), Rec(3, "2026-01-16T09:00:00Z")],
            "previous date, later in time": [Rec(2, "2026-01-15T09:00:00Z", offset="-12:00")],
        }
        for name, recs in others.items():
            with self.subTest(name):
                summary, _ = self.derived(base + recs, (policy(3, None, None, ORIGIN_A),))
                self.assertEqual(self.body(summary)["latest"]["record_ids"], ["1"])


# ---- R11 ----

class R11ValueAndState(Checks):
    def test_resolved_points_only_are_measured(self) -> None:
        for recs in ([Rec(1)], [Rec(1), Rec(2)], [Rec(1), Rec(2, "2026-01-15T08:00:00Z", "72610"), Rec(3, offset=None)],
                     [vector_rec("weight-minimal", 77), vector_rec("weight-maximal", 78),
                      vector_rec("weight-other-context", 97)]):
            with self.subTest(records=len(recs)):
                summary, expected = self.derived(recs)
                self.assertEqual(expected.state, "measured")
                self.assertIsNotNone(summary.body_bytes)

    def test_any_non_contributor_makes_partial(self) -> None:
        base = [Rec(1, "2026-01-15T06:00:00Z")]
        others = {
            "earlier tie": [Rec(2, "2026-01-15T05:00:00Z"), Rec(3, "2026-01-15T05:00:00Z", "72610")],
            "tied last instant": [Rec(2, "2026-01-15T08:00:00Z"), Rec(3, "2026-01-15T08:00:00Z", "72610")],
            "quarantined": [Rec(2, status="quarantine")],
            "failed": [Rec(2, status="failed")],
            "in conflict": [Rec(2, status="conflict")],
            "policy-pending": [Rec(2, status="policy-pending")],
            "unmodeled": [Rec(2, status="unmodeled")],
        }
        for name, recs in others.items():
            with self.subTest(name):
                summary, expected = self.derived(base + recs)
                self.assertEqual(expected.state, "partial")
                self.assertEqual(json.loads(summary.header_bytes)["primary_state"], "partial")

    def test_nothing_attributed_is_missing(self) -> None:
        for name, recs, policies in (
            ("empty", [], ()),
            ("neighbours", [Rec(1, "2026-01-14T07:00:00Z"), Rec(2, "2026-01-16T07:00:00Z", status="quarantine")], ()),
            ("excluded", [Rec(1, origin=ORIGIN_B), Rec(2, status="conflict", origin=ORIGIN_C)],
             (policy(1, None, None, ORIGIN_A),)),
        ):
            with self.subTest(name):
                summary, expected = self.derived(recs, policies)
                self.assertEqual(expected.state, "missing")
                self.assertEqual(json.loads(summary.evidence_bytes)["evidence"], [])
                self.assertIsNone(summary.body_bytes)
                self.assertIsNone(decode_weight_series_body(summary))

    def test_no_resolved_point_has_no_value(self) -> None:
        cases = {
            "only a tie": ([Rec(1), Rec(2, grams="72610")], "unresolved"),
            "failed and quarantined": ([Rec(1, status="failed"), Rec(2, status="quarantine")], "failed"),
            "quarantined and policy-pending": ([Rec(1, status="quarantine"), Rec(2, status="policy-pending")],
                                               "quarantined"),
            "policy-pending and a tie": ([Rec(1, status="policy-pending"), Rec(2), Rec(3, grams="72610")],
                                         "policy-pending"),
            "in conflict": ([Rec(1, status="conflict")], "unresolved"),
            "unmodeled": ([Rec(1, status="unmodeled")], "unresolved"),
            "selection-unresolved": ([Rec(1), Rec(2, "2026-01-15T08:00:00Z", origin=ORIGIN_B)], "unresolved"),
        }
        for name, (recs, state) in cases.items():
            with self.subTest(name):
                summary, expected = self.derived(recs)
                self.assertEqual(expected.state, state)
                self.assertIsNone(summary.body_bytes)
                self.assertIsNone(json.loads(summary.header_bytes)["body_sha256"])
                self.assertIsNone(decode_weight_series_body(summary))

    def test_state_matches_the_rule_on_generated_days(self) -> None:
        windows = generated_windows()
        self.assertGreaterEqual(len(windows), 60)
        expectations = [model(recs, policies) for recs, policies in windows]
        # The generated windows reach every state, standing, and condition, groups across dates, and a withheld latest.
        self.assertEqual({e.state for e in expectations}, set(summary_contract.PRIMARY_STATES))
        self.assertEqual({entry[3] for e in expectations for entry in e.entries}, set(STANDINGS))
        self.assertEqual({c for e in expectations for c in e.conditions},
                         {"duplicate-grouped", "equal-time-conflict", "selection-unresolved", "inferred-attribution",
                          "source-conflict"})
        self.assertTrue(any(e.body is not None and e.body.latest is None for e in expectations))
        self.assertTrue(any(e.grouped_across_dates for e in expectations))
        self.assertTrue(any(len(recs) == 40 for recs, _ in windows))
        self.assertTrue(any(rec.kind == OTHER_KIND and rec.usable for recs, _ in windows for rec in recs))
        for number, (recs, policies) in enumerate(windows):
            with self.subTest(window=number):
                self.derived(recs, policies)
                # The same window, seen from each neighbouring date that holds all of it.
                for day in (D - timedelta(days=1), D + timedelta(days=1)):
                    lo, hi = window_of(day)
                    self.derived([rec for rec in recs if lo <= rec.date <= hi], policies, day=day)


# ---- R12 ----

class R12BodyLayout(Checks):
    def test_body_bytes_match_the_layout(self) -> None:
        day = date(2026, 11, 28)
        recs = [Rec(40, "2026-11-28T06:02:11.500Z", "72610"), Rec(41, "2026-11-28T07:15:00Z"),
                Rec(57, "2026-11-28T07:15:00.000Z")]
        summary, _ = self.derived(recs, day=day)
        self.assertEqual(summary.body_bytes, (
            b'{"latest":{"instant":"2026-11-28T07:15:00.000000000Z","record_ids":["41","57"],"weight_grams":72500.5},'
            b'"points":[{"instant":"2026-11-28T06:02:11.500000000Z","record_ids":["40"],"weight_grams":72610},'
            b'{"instant":"2026-11-28T07:15:00.000000000Z","record_ids":["41","57"],"weight_grams":72500.5}],'
            b'"ties":[]}'))
        self.assertEqual(json.loads(summary.header_bytes)["body_sha256"], sha(summary.body_bytes))
        recs = [Rec(9, "2026-11-28T05:00:00Z", "72610"), Rec(10, "2026-11-28T05:00:00Z", "72611"),
                Rec(100, "2026-11-28T06:00:00Z")]
        summary, _ = self.derived(recs, day=day)
        self.assertEqual(summary.body_bytes, (
            b'{"latest":{"instant":"2026-11-28T06:00:00.000000000Z","record_ids":["100"],"weight_grams":72500.5},'
            b'"points":[{"instant":"2026-11-28T06:00:00.000000000Z","record_ids":["100"],"weight_grams":72500.5}],'
            b'"ties":[{"instant":"2026-11-28T05:00:00.000000000Z","record_ids":["9","10"]}]}'))
        summary, _ = self.derived([vector_rec("weight-minimal", 77), vector_rec("weight-maximal", 78),
                                   vector_rec("weight-other-context", 97)])
        self.assertEqual(summary.body_bytes, (
            b'{"latest":{"instant":"2026-01-15T07:30:00.250000000Z","record_ids":["78","97"],"weight_grams":72500.5},'
            b'"points":[{"instant":"2026-01-15T07:30:00.000000000Z","record_ids":["77"],"weight_grams":72500.5},'
            b'{"instant":"2026-01-15T07:30:00.250000000Z","record_ids":["78","97"],"weight_grams":72500.5}],'
            b'"ties":[]}'))

    def test_masses_are_exact_canonical_numbers(self) -> None:
        tokens = ("72610", "72610.0", "72500.5", "0", "0.1", "0.5", "1e-7", "5e-324", "2.2250738585072014e-308",
                  "72500.12345678902", "999999.9999999999", "1000000", "62999.99999999999", "81234.567",
                  "333333.3333333333", "123457", "7.25e4", "1E6")
        recs = [Rec(k + 1, f"2026-01-15T{k:02d}:00:00Z", token) for k, token in enumerate(tokens)]
        summary, expected = self.derived(recs)
        body = summary.body_bytes.decode()
        decoded = decode_weight_series_body(summary)
        for k, token in enumerate(tokens):
            with self.subTest(token=token):
                mass = float(json.loads(token))
                self.assertIn('"record_ids":["%d"],"weight_grams":%s}' % (k + 1, es_number(mass)), body)
                self.assertEqual(bits(decoded.points[k].weight_grams), bits(mass))
        # A group's members carry one value; an equal value written differently is still one value.
        summary, _ = self.derived([Rec(1, grams="72610"), Rec(2, grams="72610.0"), Rec(3, grams="7.261e4")])
        self.assertEqual(self.body(summary)["points"], [{"instant": "2026-01-15T07:15:00.000000000Z",
                                                         "record_ids": ["1", "2", "3"], "weight_grams": 72610}])
        # The nearest distinct masses stay distinct.
        summary, _ = self.derived([Rec(1, grams="72500.5"), Rec(2, grams=repr(math.nextafter(72500.5, math.inf))),
                                   Rec(3, "2026-01-15T06:00:00Z")])
        self.assertEqual(len(self.body(summary)["ties"]), 1)

    def test_instants_are_canonical_nanosecond_text(self) -> None:
        spellings = ("2026-01-15T07:15:00Z", "2026-01-15T07:15:00.250Z", "2026-01-15T07:15:00.250000Z",
                     "2026-01-15T07:15:00.250000001Z", "2026-01-15T07:15:00.000001Z", "2026-01-15T00:00:00.000000000Z",
                     "2026-01-15T23:59:59.999999999Z")
        summary, _ = self.derived([Rec(k + 1, text) for k, text in enumerate(spellings)])
        self.assertEqual([p["instant"] for p in self.body(summary)["points"]], [
            "2026-01-15T00:00:00.000000000Z", "2026-01-15T07:15:00.000000000Z", "2026-01-15T07:15:00.000001000Z",
            "2026-01-15T07:15:00.250000000Z", "2026-01-15T07:15:00.250000001Z", "2026-01-15T23:59:59.999999999Z"])
        self.assertEqual(self.body(summary)["points"][3]["record_ids"], ["2", "3"])
        for day, text, expected in (
            (date(1969, 12, 31), "1969-12-31T23:59:59.999999999Z", "1969-12-31T23:59:59.999999999Z"),
            (date(1, 1, 1), "0001-01-01T00:00:00.000000001Z", "0001-01-01T00:00:00.000000001Z"),
            (date(999, 3, 1), "0999-03-01T01:02:03.004Z", "0999-03-01T01:02:03.004000000Z"),
            (date(9999, 12, 31), "9999-12-31T23:59:59.999999999Z", "9999-12-31T23:59:59.999999999Z"),
        ):
            with self.subTest(text=text):
                summary, _ = self.derived([Rec(1, text)], day=day)
                self.assertEqual(self.body(summary)["latest"]["instant"], expected)
                self.assertEqual(decode_weight_series_body(summary).latest.instant_ns, epoch_ns(text))

    def test_body_carries_no_origin_or_derived_measure(self) -> None:
        recs = [Rec(1, "2026-01-15T06:00:00Z", "72610", offset="+05:30"), Rec(2, "2026-01-15T07:15:00Z", offset=None),
                Rec(3, "2026-01-15T07:15:00Z", offset="-05:00"), Rec(4, "2026-01-15T05:00:00Z", "72400"),
                Rec(5, "2026-01-15T05:00:00Z", "72401"), Rec(6, "2026-01-15T08:00:00Z", status="quarantine")]
        summary, _ = self.derived(recs)
        body = self.body(summary)
        self.assertEqual(set(body), {"latest", "points", "ties"})
        for point in body["points"] + [body["latest"]]:
            self.assertEqual(set(point), {"instant", "record_ids", "weight_grams"})
        for tie in body["ties"]:
            self.assertEqual(set(tie), {"instant", "record_ids"})
        text = summary.body_bytes.decode()
        for banned in (ORIGIN_A, HC, "+05:30", "-05:00", "11:30", "02:15", "72400", "72401", "local", "offset", "count",
                       "average", "mean", "min", "max", "trend", "bmi", "kg", FALLBACK, "policy", "synthetic-source"):
            self.assertNotIn(banned, text)


# ---- R13 ----

class R13Decoder(Checks):
    def test_decode_round_trips(self) -> None:
        scenarios = [
            ([Rec(40, "2026-01-15T06:02:11.500Z", "72610"), Rec(41), Rec(57, "2026-01-15T07:15:00.000Z")], ()),
            ([Rec(40, "2026-01-15T06:02:11.500Z", "72610"), Rec(41), Rec(57, grams="72400")], ()),
            ([Rec(9, "2026-01-15T05:00:00Z", grams="0.1"), Rec(10, "2026-01-15T05:00:00Z", "5e-324"), Rec(100)], ()),
            ([vector_rec("weight-minimal", 77), vector_rec("weight-maximal", 78)], ()),
        ] + [window for window in generated_windows() if model(*window).body is not None][:20]
        for number, (recs, policies) in enumerate(scenarios):
            with self.subTest(scenario=number):
                summary, expected = self.derived(recs, policies)
                stored = summary_contract.decode_summary(summary.header_bytes, summary.evidence_bytes,
                                                         summary.body_bytes)
                self.check_body(decode_weight_series_body(stored), expected.body)
        for recs in ([], [Rec(1, status="quarantine")], [Rec(1), Rec(2, grams="72610")]):
            summary, _ = self.derived(recs)
            self.assertIsNone(decode_weight_series_body(summary))
            self.assertIsNone(decode_weight_series_body(summary_contract.decode_summary(
                summary.header_bytes, summary.evidence_bytes, None)))
        # A body this suite writes decodes to the values it holds, with records in numeric order.
        t0, t1, t2 = (epoch_ns(text) for text in ("2026-01-15T05:00:00Z", "2026-01-15T06:00:00.500Z",
                                                  "2026-01-15T07:00:00.000000001Z"))
        body = WeightSeriesBody(WeightPoint(t2, 72500.5, (9, 10, 100)),
                                (WeightPoint(t1, 72610.0, (2**64,)), WeightPoint(t2, 72500.5, (9, 10, 100))),
                                (WeightTie(t0, (3, 41)),))
        self.check_body(decode_weight_series_body(crafted_summary(encoded(body_json(body)))), body)
        withheld = WeightSeriesBody(None, (WeightPoint(t0, 1.0, (1,)),), (WeightTie(t2, (2,)),))
        self.check_body(decode_weight_series_body(crafted_summary(encoded(body_json(withheld)))), withheld)

    def test_decode_refuses_other_derivations_and_bad_bodies(self) -> None:
        t0, t1, t2, t3 = ("2026-01-15T05:00:00.000000000Z", "2026-01-15T06:00:00.000000000Z",
                          "2026-01-15T07:00:00.000000000Z", "2026-01-15T08:00:00.000000000Z")

        def point(instant, ids=("9", "10"), grams=72500.5):
            return {"instant": instant, "record_ids": list(ids), "weight_grams": grams}

        good = {"latest": point(t2), "points": [point(t1, ("100",), 72610.0), point(t2)],
                "ties": [{"instant": t0, "record_ids": ["3", "41"]}]}
        self.assertIsNotNone(decode_weight_series_body(crafted_summary(encoded(good))))

        def bad(**change):
            value = json.loads(json.dumps(good))
            value.update(change)
            return value

        bodies = {
            "extra key": bad(count=2),
            "missing ties": {k: v for k, v in good.items() if k != "ties"},
            "missing latest": {k: v for k, v in good.items() if k != "latest"},
            "point extra key": bad(points=[dict(point(t1, ("100",)), origin=ORIGIN_A), point(t2)]),
            "point missing mass": bad(points=[{"instant": t1, "record_ids": ["100"]}, point(t2)]),
            "tie with a value": bad(ties=[{"instant": t0, "record_ids": ["3"], "weight_grams": 1.0}]),
            "points unsorted": bad(points=[point(t2), point(t1, ("100",))]),
            "point instant repeated": bad(points=[point(t2, ("100",)), point(t2)]),
            "ties unsorted": bad(ties=[{"instant": t0, "record_ids": ["3"]},
                                       {"instant": "2026-01-15T04:00:00.000000000Z", "record_ids": ["4"]}]),
            "tie at a point's instant": bad(ties=[{"instant": t1, "record_ids": ["3"]}]),
            "records unsorted as numbers": bad(latest=point(t2, ("10", "9")), points=[point(t1, ("100",)),
                                                                                     point(t2, ("10", "9"))]),
            "record repeated": bad(latest=point(t2, ("9", "9")), points=[point(t1, ("100",)), point(t2, ("9", "9"))]),
            "no records": bad(latest=point(t2, ()), points=[point(t1, ("100",)), point(t2, ())]),
            "tie without records": bad(ties=[{"instant": t0, "record_ids": []}]),
            "records as numbers": bad(ties=[{"instant": t0, "record_ids": [3, 41]}]),
            "record with a leading zero": bad(ties=[{"instant": t0, "record_ids": ["03", "41"]}]),
            "record zero": bad(ties=[{"instant": t0, "record_ids": ["0", "41"]}]),
            "instant without nine digits": bad(ties=[{"instant": "2026-01-15T05:00:00Z", "record_ids": ["3"]}]),
            "instant with six digits": bad(ties=[{"instant": "2026-01-15T05:00:00.000000Z", "record_ids": ["3"]}]),
            "point instant without nine digits": bad(points=[point("2026-01-15T06:00:00Z", ("100",), 72610.0),
                                                             point(t2)]),
            "point instant with three digits": bad(points=[point("2026-01-15T06:00:00.000Z", ("100",), 72610.0),
                                                           point(t2)]),
            "latest instant with six digits": bad(latest=point("2026-01-15T07:00:00.000000Z")),
            "instant with an offset": bad(ties=[{"instant": "2026-01-15T05:00:00.000000000+00:00",
                                                 "record_ids": ["3"]}]),
            "instant not a date": bad(ties=[{"instant": "2026-02-30T05:00:00.000000000Z", "record_ids": ["3"]}]),
            "instant a number": bad(ties=[{"instant": 1768453200000000000, "record_ids": ["3"]}]),
            "mass as text": bad(latest=point(t2, grams="72500.5"), points=[point(t1, ("100",)), point(t2, grams="72500.5")]),
            "mass null": bad(latest=point(t2, grams=None), points=[point(t1, ("100",)), point(t2, grams=None)]),
            "mass true": bad(latest=point(t2, grams=True), points=[point(t1, ("100",)), point(t2, grams=True)]),
            "latest null at a resolved last instant": bad(latest=None),
            "latest at an earlier point": bad(latest=point(t1, ("100",), 72610.0)),
            "latest with another mass": bad(latest=point(t2, grams=72500.25)),
            "latest with other records": bad(latest=point(t2, ("9",))),
            "latest at an instant with no point": bad(latest=point(t3)),
            "latest set at a tied last instant": bad(ties=[{"instant": t3, "record_ids": ["3"]}]),
            "points not a list": bad(points=point(t2)),
            "ties not a list": bad(ties={"instant": t0, "record_ids": ["3"]}),
            "latest not an object": bad(latest=5),
            # R11: a body exists only when the day has a resolved point.
            "no points": {"latest": None, "points": [], "ties": []},
            "no points, with ties": {"latest": None, "points": [],
                                     "ties": [{"instant": t0, "record_ids": ["3", "41"]},
                                              {"instant": t2, "record_ids": ["9"]}]},
        }
        for name, value in bodies.items():
            with self.subTest(body=name):
                summary = crafted_summary(encoded(value))
                self.refused(INVALID, decode_weight_series_body, summary=summary)
                self.refused(INVALID, decode_weight_series_body, summary=summary_contract.decode_summary(
                    summary.header_bytes, summary.evidence_bytes, summary.body_bytes))
        others = {
            "next version": crafted_summary(encoded(good), derivation="derive-weight-series@2"),
            "another derivation": crafted_summary(encoded(good), derivation="derive-daily-steps@1"),
            "another measure": crafted_summary(encoded(good), measure="daily-steps", record_type="steps",
                                               processor="interpret-steps@1"),
            "another measure, no body": crafted_summary(None, measure="daily-steps", record_type="steps",
                                                        processor="interpret-steps@1", standing="quarantined"),
            "another derivation, no body": crafted_summary(None, derivation="derive-weight-series@2",
                                                           standing="quarantined"),
        }
        for name, summary in others.items():
            with self.subTest(summary=name):
                self.refused(INVALID, decode_weight_series_body, summary=summary)
        for value in (None, b"{}", "summary", crafted_summary(encoded(good)).header, 5):
            with self.subTest(argument=type(value).__name__):
                self.refused(INVALID, decode_weight_series_body, summary=value)


# ---- R14 ----

class R14BuiltThroughSummaryContract(Checks):
    def final_call(self, recs, policies=(), positions=POSITIONS):
        spy = Spy(summary_contract.build_summary)
        with replaced(summary_contract, "build_summary", spy):
            summary, expected = self.derived(recs, policies, positions=positions)
        self.assertGreaterEqual(len(spy.calls), 1)
        args, kwargs = spy.calls[-1]
        self.assertEqual(args, ())
        return summary, expected, kwargs

    def test_summary_is_built_through_summary_contract(self) -> None:
        scenarios = [
            ([Rec(40, "2026-01-15T06:02:11.500Z", "72610"), Rec(41), Rec(57), Rec(9, status="quarantine"),
              Rec(3, "2026-01-15T05:00:00Z", offset=None)], (policy(7, None, None, ORIGIN_A),)),
            ([Rec(1), Rec(2, grams="72610"), Rec(5, status="conflict")], ()),
            ([], ()),
        ] + generated_windows()[:12]
        for number, (recs, policies) in enumerate(scenarios):
            with self.subTest(scenario=number):
                summary, expected, kwargs = self.final_call(recs, policies)
                self.assertEqual(set(kwargs), {"measure", "record_type", "local_date", "derivation_version",
                                               "processor_version", "source_selection_policy", "evidence",
                                               "reported_conditions", "positions", "body"})
                self.assertEqual((kwargs["measure"], kwargs["record_type"], kwargs["local_date"],
                                  kwargs["derivation_version"], kwargs["processor_version"],
                                  kwargs["source_selection_policy"]),
                                 (MEASURE, RECORD_TYPE, D, DERIVATION_VERSION, PV, expected.policy))
                entries = sorted(kwargs["evidence"], key=lambda entry: entry.record_id)
                self.assertEqual([dataclasses.astuple(entry) for entry in entries], list(expected.entries))
                self.assertEqual(set(kwargs["reported_conditions"]), set(expected.reported))
                self.assertEqual(kwargs["body"], expected.body_bytes)
                again = summary_contract.build_summary(**kwargs)
                self.assertEqual(again, summary)
                self.assertEqual(summary_contract.decode_summary(summary.header_bytes, summary.evidence_bytes,
                                                                 summary.body_bytes), summary)

    def test_manifest_lists_every_attributed_record(self) -> None:
        recs = [Rec(1), Rec(2, status="conflict"), Rec(3, status="failed"), Rec(4, status="failed-revision"),
                Rec(5, status="quarantine"), Rec(6, status="policy-pending", outcome_identity=FALLBACK),
                Rec(7, status="unmodeled"), Rec(8, "2026-01-15T08:00:00Z", offset=None),
                Rec(9, "2026-01-15T09:00:00Z"), Rec(10, "2026-01-15T09:00:00Z", "72610"),
                Rec(11, "2026-01-16T09:00:00Z")]
        summary, expected = self.derived(recs)
        manifest = json.loads(summary.evidence_bytes)["evidence"]
        self.assertEqual([entry["record_id"] for entry in manifest], [str(k) for k in range(1, 11)])
        by_id = {int(entry["record_id"]): entry for entry in manifest}
        # Contributing entries name the current revision's outcome identity, which the store links.
        items = {item.record_id: item for item in evidence(recs)}
        for record_id in (1, 8):
            self.assertEqual(by_id[record_id]["standing"], "contributing")
            self.assertEqual(by_id[record_id]["outcome_id"], str(items[record_id].outcome.outcome_id))
            self.assertEqual(by_id[record_id]["policy_identity"], items[record_id].outcome.policy_identity)
        self.assertEqual(by_id[8]["policy_identity"], FALLBACK)
        self.assertEqual({record_id: by_id[record_id]["standing"] for record_id in range(2, 11) if record_id != 8}, {
            2: "in-conflict", 3: "failed", 4: "failed", 5: "quarantined", 6: "policy-pending", 7: "unresolved",
            9: "unresolved", 10: "unresolved"})
        self.assertEqual(json.loads(summary.header_bytes)["coverage"], {
            "contributing": 2, "unresolved": 3, "in-conflict": 1, "policy-pending": 1, "failed": 2, "quarantined": 1})

    def test_positions_pass_through_unchanged(self) -> None:
        plus_five = timezone(timedelta(hours=5, minutes=30))
        positions = (
            DeliveryPosition("installation-z", 2**53 + 1, datetime(2026, 1, 18, 3, 30, 0, 123456, tzinfo=plus_five),
                             datetime(2026, 1, 18, 3, 30, 1, tzinfo=plus_five)),
            DeliveryPosition("installation-a", 41, datetime(2026, 1, 17, 22, tzinfo=UTC),
                             datetime(2026, 1, 17, 22, 0, 3, tzinfo=UTC)),
            DeliveryPosition("installation-m", 7, datetime(2026, 1, 17, 12, tzinfo=timezone(timedelta(hours=-8))),
                             datetime(2026, 1, 17, 12, tzinfo=timezone(timedelta(hours=-8)))),
        )
        for recs in ([Rec(1), Rec(2, grams="72610")], [Rec(1)], []):
            with self.subTest(records=len(recs)):
                summary, expected, kwargs = self.final_call(recs, positions=positions)
                self.assertEqual(tuple(kwargs["positions"]), positions)
                watermark = json.loads(summary.header_bytes)["watermark"]
                self.assertEqual([p["installation_id"] for p in watermark["positions"]],
                                 ["installation-a", "installation-m", "installation-z"])
                self.assertEqual(watermark["positions"][2]["receipt_time"], "2026-01-17T22:00:00.123456Z")
                self.assertEqual(watermark["positions"][2]["sequence"], str(2**53 + 1))


# ---- R15 ----

class R15RecomputedFromEvidence(Checks):
    def test_removing_a_group_member_reverses_the_group(self) -> None:
        a, b, other = Rec(1), Rec(2, origin=ORIGIN_A), Rec(3, "2026-01-15T06:00:00Z", "72610")
        _, grouped = self.derived([a, b, other])
        self.assertEqual(grouped.conditions, ("duplicate-grouped",))
        for kept in (a, b):
            summary, expected = self.derived([kept, other])
            self.assertEqual(expected.conditions, ())
            self.assertEqual(self.body(summary)["latest"]["record_ids"], [str(kept.record_id)])
        # A record whose revision moves to another instant leaves the group too.
        summary, expected = self.derived([a, dataclasses.replace(b, instant="2026-01-15T07:15:00.000000001Z"), other])
        self.assertEqual((expected.conditions, len(self.body(summary)["points"])), ((), 3))

    def test_removing_a_tied_value_resolves_the_instant(self) -> None:
        a, b, c = Rec(1), Rec(2, grams="72610"), Rec(3, "2026-01-15T06:00:00Z")
        summary, tied = self.derived([a, b, c])
        self.assertEqual((tied.state, self.body(summary)["latest"]), ("partial", None))
        for kept in (a, b):
            summary, expected = self.derived([kept, c])
            self.assertEqual((expected.state, expected.conditions), ("measured", ()))
            self.assertEqual(self.body(summary)["latest"]["record_ids"], [str(kept.record_id)])
        # A correction to an equal value groups instead; an excluded record simply stops being passed.
        summary, expected = self.derived([a, dataclasses.replace(b, grams="72500.5"), c])
        self.assertEqual(expected.conditions, ("duplicate-grouped",))
        summary, expected = self.derived([a, b, c], (policy(1, None, None, ORIGIN_A),))
        self.assertEqual(expected.state, "partial")
        summary, expected = self.derived([a, dataclasses.replace(b, origin=ORIGIN_B), c],
                                         (policy(1, None, None, ORIGIN_A),))
        self.assertEqual(expected.state, "measured")

    def test_repeated_calls_share_no_state(self) -> None:
        first = [Rec(1), Rec(2)]
        second = [Rec(1), Rec(2, grams="72610")]
        one, _ = self.derived(first)
        self.derived(second)
        self.refused(PENDING, evidence=evidence(first + [Rec(3, status="pending")]))
        self.refused(INVALID, evidence=evidence(first) + [dataclasses.replace(evidence_of(Rec(4)), origin="")])
        self.assertEqual(self.derived(first)[0], one)
        self.derived(list(reversed(second)))
        for recs, policies in generated_windows()[:10]:
            derive_weight_series(local_date=D, processor_version=PV, evidence=evidence(recs), policies=policies,
                                 positions=POSITIONS)
        stdout, _ = run_python("import test_derive_weight_series_1 as t; print(t.scenario_text())", {})
        self.assertEqual(stdout.strip().splitlines()[-1], scenario_text())


# ---- R16 ----

class R16HealthDataFree(Checks):
    def captured(self, operation, kwargs, replacements) -> WeightSeriesFailure:
        # assertRaises clears the traceback, so the failure is caught by hand while its traceback is attached.
        with contextlib.ExitStack() as stack:
            for module, name, stand_in in replacements:
                stand_in.calls.clear()
                stack.enter_context(replaced(module, name, stand_in))
            try:
                operation(**kwargs)
            except WeightSeriesFailure as failure:
                return failure
        self.fail(f"{operation.__name__} did not raise WeightSeriesFailure")

    def check_failure(self, failure: WeightSeriesFailure, expected: str, kwargs: dict) -> None:
        self.assertIs(type(failure), WeightSeriesFailure)
        self.assertEqual(failure.args, (expected,))
        self.assertIsNone(failure.__cause__)
        self.assertIsNone(failure.__context__)
        for text in (str(failure), repr(failure), repr(failure.args), repr(vars(failure)),
                     "".join(traceback.format_exception(failure))):
            self.assert_marker_free(text)
        # The caller's own frames hold its input; every frame after them belongs to the call.
        tb = failure.__traceback__
        while tb is not None and tb.tb_frame.f_code.co_filename == __file__:
            tb = tb.tb_next
        if tb is None:
            return
        rendered = "".join(traceback.TracebackException(type(failure), failure, tb, capture_locals=True).format())
        self.assert_marker_free(rendered)
        forbidden = input_objects(kwargs)
        while tb is not None:
            for name, value in tb.tb_frame.f_locals.items():
                self.assertFalse(held(value, forbidden, set()), f"{tb.tb_frame.f_code.co_name}: {name}")
            tb = tb.tb_next

    def test_failures_carry_only_their_name(self) -> None:
        summary, _ = self.derived(marker_recs(), marker_kwargs()["policies"], day=MARKER_DAY,
                                  positions=MARKER_POSITIONS)
        self.assertIn(MARKER_GRAMS, summary.body_bytes.decode())
        for name, expected, operation, kwargs, replacements in failure_cases():
            with self.subTest(name, caller="none"):
                self.check_failure(self.captured(operation, kwargs, replacements), expected, kwargs)
            with self.subTest(name, caller="handling ValueError"):
                try:
                    raise ValueError(MARKER_ORIGIN, MARKER_GRAMS, evidence(marker_recs()))
                except ValueError:
                    failure = self.captured(operation, kwargs, replacements)
                self.check_failure(failure, expected, kwargs)
            with self.subTest(name, caller="handling JSONDecodeError"):
                try:
                    json.loads('{"origin": "%s", "weight_grams": %s,}' % (MARKER_ORIGIN, MARKER_GRAMS))
                except json.JSONDecodeError:
                    failure = self.captured(operation, kwargs, replacements)
                self.check_failure(failure, expected, kwargs)

    def test_upstream_defect_is_invariant_violated(self) -> None:
        scenarios = {
            "value": ([Rec(1), Rec(2), Rec(3, "2026-01-15T06:00:00Z", "72610")], ()),
            "tie": ([Rec(1), Rec(2, grams="72610"), Rec(3, "2026-01-16T07:00:00Z")], ()),
            "no value": ([Rec(1, status="quarantine"), Rec(2, "2026-01-16T07:00:00Z")], ()),
            "selection-unresolved": ([Rec(1), Rec(2, origin=ORIGIN_B), Rec(3, "2026-01-14T07:00:00Z")], ()),
            "generated": generated_windows()[7],
        }
        for name, (recs, policies) in scenarios.items():
            kwargs = default_kwargs(evidence=evidence(recs), policies=policies)
            for module in (summary_contract, duplicate_observation_contract):
                attribute = "build_summary" if module is summary_contract else "resolve"
                calls = counted_calls(module, attribute, derive_weight_series, kwargs)
                if module is summary_contract:
                    self.assertGreaterEqual(calls, 1)
                if calls == 0:
                    continue
                with self.subTest(name, refused=attribute):
                    stand_in = Spy(getattr(module, attribute), calls, upstream_refusal(module, attribute))
                    failure = self.captured(derive_weight_series, kwargs, [(module, attribute, stand_in)])
                    self.assertEqual(len(stand_in.calls), calls)
                    self.check_failure(failure, INVARIANT, kwargs)
        # A refusal of the caller's positions is the caller's fault, whatever upstream call would make it.
        self.refused(INVALID, evidence=evidence(scenarios["value"][0]), positions=())

    def test_reprs_carry_no_values_instants_or_origins(self) -> None:
        header, body, identity = revision(MARKER_RECORD, MARKER_RECORD + 3, MARKER_ORIGIN, MARKER_INSTANT, "+00:00",
                                          MARKER_GRAMS)
        revision_bytes = RevisionBytes(header, body)
        outcome = WeightOutcome(MARKER_RECORD + 1, "revision", PV, FALLBACK, revision_bytes)
        ns = epoch_ns(MARKER_INSTANT)
        point = WeightPoint(ns, float(MARKER_GRAMS), (MARKER_RECORD, MARKER_RECORD + 1))
        values = [
            revision_bytes,
            outcome,
            WeightOutcome(MARKER_RECORD + 2, "quarantine", PV, FALLBACK, None),
            WeightEvidence(MARKER_RECORD, MARKER_ORIGIN + "-kind", MARKER_ORIGIN, MARKER_RECORD + 3, "projection",
                           outcome, False, outcome),
            SelectionPolicy(MARKER_RECORD, MARKER_DAY, MARKER_DAY + timedelta(days=1),
                            ((MARKER_ORIGIN + "-kind", MARKER_ORIGIN),)),
            point,
            WeightTie(ns, (MARKER_RECORD,)),
            WeightSeriesBody(point, (point,), (WeightTie(ns + 10**9, (MARKER_RECORD + 2,)),)),
        ]
        identities = {str(MARKER_RECORD + k) for k in range(4)}
        for value in values:
            with self.subTest(type(value).__name__):
                for text in (repr(value), str(value)):
                    for marker in marker_texts():
                        if marker not in identities:
                            self.assertNotIn(marker, text)
                    for banned in ("datetime.date", "b'", 'b"', "2031", str(ns + 10**9)):
                        self.assertNotIn(banned, text)


if __name__ == "__main__":
    unittest.main()
