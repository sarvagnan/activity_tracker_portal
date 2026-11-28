"""Acceptance tests for `derive-daily-steps@1`.

Requirement numbers refer to `packs/derive-daily-steps-1.spec.md`. Every Canonical Revision is built by the
published `interpret_source_projection.interpret` with `interpret_steps.PROCESSOR`, from the Steps vectors in
`projection/v1/vectors/positive.json` or from hand-built synthetic Steps projections. Tests that need bad bytes
change real bytes. Record identities, origins, instants, offsets, counts, policies, and delivery positions are
synthetic. Expected summaries come from a short model of R7-R13 written in this file, which works from the
fixture facts and writes the RFC 8785 header, evidence manifest, and body with its own encoder; it never reads the
unit's output. Marker values prove that failures, tracebacks, and reprs carry no input.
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
import os
import random
import re
import signal
import subprocess
import sys
import time
import traceback
import types
import unittest
import weakref
from datetime import date, datetime, timedelta, timezone
from importlib.resources import files as resource_files
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from activity_tracker_portal import interpret_steps, summary_contract
from activity_tracker_portal.derive_daily_steps import (
    DERIVATION_VERSION,
    FAILURES,
    MEASURE,
    PROCESSOR_VERSION,
    RECORD_TYPE,
    WINDOW_DAYS,
    DailyStepsFailure,
    SelectionPolicy,
    StepsEvidence,
    StepsOutcome,
    StepsRevision,
    derive_daily_steps,
    evidence_window,
)
from activity_tracker_portal.interpret_source_projection import (
    CanonicalRevision,
    FallbackTimezonePolicy,
    ProcessingInput,
    interpret,
)

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
CONTRACT = json.loads((ROOT / "governance/scopes/derive-daily-steps.1.json").read_text(encoding="utf-8"))
EFFECTS = json.loads((ROOT / "packs/derive-daily-steps-1.effects.json").read_text(encoding="utf-8"))
SCOPE_MAP = (ROOT / "docs/governance/scope-map.md").read_text(encoding="utf-8")
POSITIVE = json.loads((ROOT / "projection/v1/vectors/positive.json").read_text(encoding="utf-8"))["vectors"]
STEPS_VECTORS = {vector["name"]: vector for vector in POSITIVE if vector["record_type"] == "steps"}

V1 = "derive-daily-steps@1"
PV = "interpret-steps@1"
INVALID = "daily-steps-input-invalid"
UNSUPPORTED = "daily-steps-processor-unsupported"
PENDING = "daily-steps-evidence-pending"
INVARIANT = "daily-steps-invariant-violated"
OUT_OF_RANGE = "daily-steps-total-out-of-range"
SAFE = 2**53 - 1
NS = 10**9
DAY_NS = 86_400 * NS
UTC = timezone.utc
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
EPOCH_DATE = date(1970, 1, 1)
STANDINGS = ("contributing", "unresolved", "in-conflict", "policy-pending", "failed", "quarantined")

HC = "health-connect"
KIND_B = "synthetic-kind-b"
ORIGIN_A = "org.synthetic.alpha"
ORIGIN_B = "org.synthetic.beta"
ORIGIN_C = "org.synthetic.gamma"
ORIGIN_D = "org.synthetic.delta"
SDK = "androidx.health.connect:connect-client:1.1.0"
LMT_TEXT = "2026-01-15T09:00:00Z"
DAY = date(2026, 1, 15)
PREV = DAY - timedelta(days=1)
NEXT = DAY + timedelta(days=1)
FALLBACK_IDENTITY = 'fallback-timezone:[["policy-synthetic"],"2025b"]'

IST = timezone(timedelta(hours=5, minutes=30))
POSITIONS = (
    summary_contract.DeliveryPosition("installation-b", 9, datetime(2026, 1, 16, 3, 0, 0, 250_000, tzinfo=IST),
                                      datetime(2026, 1, 16, 3, 0, 2, tzinfo=IST)),
    summary_contract.DeliveryPosition("installation-a", 41, datetime(2026, 1, 15, 22, tzinfo=UTC),
                                      datetime(2026, 1, 15, 22, 0, 3, tzinfo=UTC)),
)

# Markers: no failure, traceback, or repr may show them.
MARKER_RECORD = 8_314_159_265
MARKER_ORIGIN = "org.synthetic.origin-marker"
MARKER_KIND = "synthetic-kind-marker"
MARKER_COUNT = 731_415
MARKER_START = "07:31:41.592653589"
MARKER_BIG = 2**52 + 7_314_159
MARKER_POLICY_DATE = date(2031, 7, 29)

# R16's limit, in wall time. On the drafting machine (Apple M2), while it ran three other suites at a load average
# above 100, a reference implementation derived this day in 21 to 26 s of wall time and 11 to 12 s of CPU. On the
# same machine unloaded, it derived an earlier 200,000-record day in 6.9 to 11.1 s. The limit is more than ten times
# the slowest loaded run. A quadratic overlap search on these intervals far exceeds it.
SCALE_SIZE = 200_000
SCALE_LIMIT_SECONDS = 300.0


# ---- Time, in exact integers ----

LOCAL = re.compile(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)(?::(\d\d))?(?:\.(\d{3}|\d{6}|\d{9}))?")
INSTANT = re.compile(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d{3}|\d{6}|\d{9}))?Z")


def w(clock: str, day: date = DAY) -> str:
    """A local wall time on a date, as `YYYY-MM-DDTHH:MM[:SS[.fraction]]`."""
    return f"{day.isoformat()}T{clock}"


def offset_seconds(text: str) -> int:
    sign = -1 if text[0] == "-" else 1
    parts = [int(part) for part in text[1:].split(":")]
    return sign * (parts[0] * 3600 + parts[1] * 60 + (parts[2] if len(parts) > 2 else 0))


def instant_text(moment: datetime, fraction: str | None) -> str:
    return (f"{moment.year:04d}-{moment.month:02d}-{moment.day:02d}T{moment.hour:02d}:{moment.minute:02d}:"
            f"{moment.second:02d}" + (f".{fraction}" if fraction else "") + "Z")


def utc_text(local: str, offset: str) -> str:
    """The UTC instant text of a local wall time under a fixed offset, keeping the fraction's spelling."""
    m = LOCAL.fullmatch(local)
    wall = datetime(int(m[1]), int(m[2]), int(m[3]), int(m[4]), int(m[5]), int(m[6] or 0))
    return instant_text(wall - timedelta(seconds=offset_seconds(offset)), m[7])


def epoch_ns(text: str) -> int:
    m = INSTANT.fullmatch(text)
    whole = datetime(int(m[1]), int(m[2]), int(m[3]), int(m[4]), int(m[5]), int(m[6]), tzinfo=UTC)
    return (whole - EPOCH) // timedelta(seconds=1) * NS + int((m[7] or "").ljust(9, "0"))


def ns_text(value: int) -> str:
    seconds, fraction = divmod(value, NS)
    return instant_text(EPOCH + timedelta(seconds=seconds), f"{fraction:09d}" if fraction else None)


@functools.lru_cache(maxsize=None)
def zone(name: str) -> ZoneInfo:
    # The same packaged database the processor reads, never the host's.
    with resource_files("tzdata.zoneinfo").joinpath(*name.split("/")).open("rb") as stream:
        return ZoneInfo.from_file(stream, key=name)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---- An RFC 8785 encoder of the suite's own ----

def jcs(value) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if type(value) is int:
        assert abs(value) <= SAFE
        return str(value)
    if isinstance(value, str):
        out = ['"']
        for character in value:
            code = ord(character)
            if character in '"\\':
                out.append("\\" + character)
            elif character in "\b\f\n\r\t":
                out.append({"\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t"}[character])
            elif code < 0x20:
                out.append(f"\\u{code:04x}")
            else:
                out.append(character)
        return "".join(out) + '"'
    if isinstance(value, list):
        return "[" + ",".join(jcs(item) for item in value) + "]"
    if isinstance(value, dict):
        keys = sorted(value, key=lambda key: key.encode("utf-16-be"))
        return "{" + ",".join(jcs(key) + ":" + jcs(value[key]) for key in keys) + "}"
    raise TypeError(type(value).__name__)


def canonical_bytes(value) -> bytes:
    return jcs(value).encode("utf-8")


# ---- Synthetic Steps records and their real revisions ----

@dataclasses.dataclass(frozen=True)
class Rec:
    """The fixture facts of one Steps Source Record. `start` and `end` are UTC instant texts.

    `state` names the store facts `ev` builds: "revision" (a usable current revision), "failed-after-revision",
    "unmodeled", "policy-pending", "quarantine", "failed-after-quarantine", "failed", "conflict", or "pending".
    """

    record_id: int
    start: str
    end: str
    count: int = 100
    origin: str = ORIGIN_A
    start_offset: str | None = "+00:00"
    end_offset: str | None = "+00:00"
    zone: str | None = None
    state: str = "revision"
    kind: str = HC
    outcome_policy: str = "none"
    vector: str | None = None


def rec(record_id: int, start: str, end: str, count: int = 100, origin: str = ORIGIN_A, offset: str = "+00:00",
        end_offset: str | None = None, *, zone: str | None = None, **extra) -> Rec:
    """A record from local wall times under its offsets. With `zone`, the times are UTC and the offsets absent."""
    if zone is not None:
        return Rec(record_id, utc_text(start, "+00:00"), utc_text(end, "+00:00"), count, origin, None, None, zone,
                   **extra)
    end_offset = offset if end_offset is None else end_offset
    return Rec(record_id, utc_text(start, offset), utc_text(end, end_offset), count, origin, offset, end_offset,
               **extra)


def vector_rec(name: str, record_id: int) -> Rec:
    record = STEPS_VECTORS[name]["projection"]["record"]
    offsets = (record.get("start_zone_offset"), record.get("end_zone_offset"))
    origin = STEPS_VECTORS[name]["projection"]["metadata"]["data_origin"]["package_name"]
    return Rec(record_id, record["start_time"], record["end_time"], record["count"], origin, offsets[0], offsets[1],
               None if offsets[0] else "UTC", vector=name)


def projection_bytes(r: Rec) -> bytes:
    if r.vector is not None:
        return STEPS_VECTORS[r.vector]["bytes"].encode("utf-8")
    record = {"start_time": r.start}
    if r.start_offset is not None:
        record["start_zone_offset"] = r.start_offset
    record["end_time"] = r.end
    if r.end_offset is not None:
        record["end_zone_offset"] = r.end_offset
    record["count"] = r.count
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
        "record": record,
    }
    return json.dumps(projection, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def interpreted(r: Rec, selection_id: int) -> CanonicalRevision:
    """The record's Canonical Revision, from the published processor."""
    data = projection_bytes(r)
    metadata = json.loads(data)["metadata"]
    m = INSTANT.fullmatch(metadata["last_modified_time"])
    modified = datetime(*(int(part) for part in m.groups()[:6]), tzinfo=UTC)
    item = ProcessingInput(HC, metadata["data_origin"]["package_name"], "steps", metadata["id"], r.record_id,
                           selection_id, selection_id + 3, sha(data), modified, 1, data)
    policies = [FallbackTimezonePolicy("policy-" + r.zone.lower().replace("/", "-"), None, r.zone)] if r.zone else []
    result = interpret(item, interpret_steps.PROCESSOR, policies)
    assert type(result) is CanonicalRevision, result
    return result


def ids(r: Rec) -> tuple[int, int, int, int]:
    """The record's first selection, that selection's revision outcome, its latest selection, and that one's outcome."""
    base = r.record_id * 10
    return base + 1, base + 2, base + 5, base + 6


def build_revision(r: Rec) -> StepsRevision:
    s1, o1, _, _ = ids(r)
    result = interpreted(r, s1)
    revision = StepsRevision(o1, s1, result.processor_version, result.policy_identity, result.header_bytes,
                             result.body_bytes)
    if r.kind != HC:
        revision = edited(revision, lambda header: header.update(source_system_kind=r.kind))
    return revision


steps_revision = functools.lru_cache(maxsize=None)(build_revision)


def edited(revision: StepsRevision, change) -> StepsRevision:
    """The revision with its real header bytes decoded, changed in place by `change`, and re-encoded canonically."""
    header = json.loads(revision.header_bytes)
    assert canonical_bytes(header) == revision.header_bytes
    change(header)
    return dataclasses.replace(revision, header_bytes=canonical_bytes(header))


def rebodied(revision: StepsRevision, body: bytes, digest: bool = True) -> StepsRevision:
    """The revision with other body bytes; with `digest`, the header's body_sha256 follows them."""
    changed = dataclasses.replace(revision, body_bytes=body)
    return edited(changed, lambda header: header.update(body_sha256=sha(body))) if digest else changed


OUTCOME_KINDS = {"unmodeled": "unmodeled", "policy-pending": "policy-pending", "quarantine": "quarantine",
                 "failed-after-quarantine": "quarantine"}


def facts(r: Rec, revision: StepsRevision) -> StepsEvidence:
    s1, o1, s2, o2 = ids(r)
    state = r.state
    if state in ("revision", "failed-after-revision"):
        outcome = StepsOutcome(o1, "revision", PV, revision.policy_identity)
        return StepsEvidence(r.record_id, r.kind, r.origin, s1, "projection", outcome,
                             state == "failed-after-revision", revision)
    if state in OUTCOME_KINDS:
        outcome = StepsOutcome(o2, OUTCOME_KINDS[state], PV, r.outcome_policy)
        return StepsEvidence(r.record_id, r.kind, r.origin, s2, "projection", outcome,
                             state == "failed-after-quarantine", revision)
    if state == "failed":
        return StepsEvidence(r.record_id, r.kind, r.origin, s2, "projection", None, True, revision)
    if state == "conflict":
        return StepsEvidence(r.record_id, r.kind, r.origin, s2, "conflict", None, False, revision)
    assert state == "pending", state
    return StepsEvidence(r.record_id, r.kind, r.origin, s2, "projection", None, False, revision)


def ev(r: Rec) -> StepsEvidence:
    """The store facts of a record, with its real revision."""
    return facts(r, steps_revision(r))


def policy(policy_id: int, origins, first: date | None = None, last: date | None = None,
           kind: str = HC) -> SelectionPolicy:
    return SelectionPolicy(policy_id, "daily-steps", "steps", tuple((kind, origin) for origin in origins), first, last)


def arguments(recs=(), policies=(), day: date = DAY, positions=POSITIONS, processor_version: str = PV,
              items=None) -> dict:
    return dict(local_date=day, processor_version=processor_version,
                evidence=[ev(r) for r in recs] if items is None else items,
                policies=list(policies), positions=list(positions))


@contextlib.contextmanager
def widened_count():
    """Widen interpret_steps' count bound to 2^53 - 1, for the processor and for the unit (R13)."""
    with mock.patch.object(interpret_steps, "COUNT_MAX", SAFE):
        yield


# ---- Independent model of R7-R13, with summary-contract@1's header and manifest ----

def applied_seconds(zone_name: str | None, offset: str | None, instant: int) -> int:
    if offset is not None:
        return offset_seconds(offset)
    delta = datetime.fromtimestamp(instant // NS, tz=zone(zone_name)).utcoffset()
    return delta.days * 86_400 + delta.seconds


def placement(r: Rec) -> tuple[int, int, date, date]:
    """The record's exact instants and its first and last local dates (R8)."""
    return interval_placement(r.start, r.end, r.start_offset, r.end_offset, r.zone)


@functools.lru_cache(maxsize=None)
def interval_placement(start_text: str, end_text: str, start_offset: str | None, end_offset: str | None,
                       zone_name: str | None) -> tuple[int, int, date, date]:
    start, end = epoch_ns(start_text), epoch_ns(end_text)
    start_local = start + applied_seconds(zone_name, start_offset, start) * NS
    end_local = end + applied_seconds(zone_name, end_offset, end) * NS
    first = EPOCH_DATE + timedelta(days=start_local // DAY_NS)
    last = EPOCH_DATE + timedelta(days=end_local // DAY_NS)
    if last > first and end_local % DAY_NS == 0:
        last -= timedelta(days=1)
    return start, end, min(first, last), max(first, last)


def overlapping_ids(intervals) -> set[int]:
    """Records whose half-open interval shares time with another's: every member of a chain of two or more."""
    out: set[int] = set()
    group: list[int] = []
    reach = None
    for start, end, record_id in sorted(intervals):
        if group and start < reach:
            group.append(record_id)
            reach = max(reach, end)
        else:
            if len(group) >= 2:
                out.update(group)
            group, reach = [record_id], end
    if len(group) >= 2:
        out.update(group)
    return out


def entry(r: Rec, revision: StepsRevision, unresolved: bool) -> tuple:
    s1, o1, s2, o2 = ids(r)
    state = r.state
    if state == "revision":
        return (r.record_id, s1, o1, "unresolved" if unresolved else "contributing", PV, revision.policy_identity)
    if state == "failed-after-revision":
        return (r.record_id, s1, None, "failed", PV, None)
    if state in ("failed", "failed-after-quarantine"):
        return (r.record_id, s2, None, "failed", PV, None)
    if state == "conflict":
        return (r.record_id, s2, None, "in-conflict", None, None)
    standing = {"unmodeled": "unresolved", "policy-pending": "policy-pending", "quarantine": "quarantined"}[state]
    return (r.record_id, s2, o2, standing, PV, r.outcome_policy)


def time_text(value: datetime) -> str:
    u = value.astimezone(UTC)
    return (f"{u.year:04d}-{u.month:02d}-{u.day:02d}T{u.hour:02d}:{u.minute:02d}:{u.second:02d}."
            f"{u.microsecond:06d}Z")


def model(day: date, recs, policies=(), positions=POSITIONS, revisions=None) -> tuple:
    """("summary", header bytes, evidence bytes, body bytes or None) or ("failure", name)."""
    covering = [p for p in policies if (p.first_date is None or p.first_date <= day)
                and (p.last_date is None or day <= p.last_date)]
    if len(covering) > 1:
        return ("failure", INVALID)
    chosen = covering[0] if covering else None
    attributed = []
    for r in recs:
        start, end, first, last = placement(r)
        if not first <= day <= last:
            continue
        if chosen is not None and (r.kind, r.origin) not in chosen.origins:
            continue
        attributed.append((r, start, end, first != last))
    if any(r.state == "pending" for r, *_ in attributed):
        return ("failure", PENDING)
    usable = [item for item in attributed if item[0].state == "revision"]
    conditions = set()
    unresolved = {r.record_id for r, _, _, crossing in usable if crossing}
    if unresolved:
        conditions.add("unallocatable-interval")
    if chosen is None and len({(r.kind, r.origin) for r, *_ in usable}) >= 2:
        unresolved = {r.record_id for r, *_ in usable}
        conditions.add("selection-unresolved")
    else:
        overlapping = overlapping_ids([(s, e, r.record_id) for r, s, e, crossing in usable if not crossing])
        if overlapping:
            conditions.add("unallocatable-interval")
        unresolved |= overlapping
    contributing = [r for r, *_ in usable if r.record_id not in unresolved]
    total = sum(r.count for r in contributing)
    if total > SAFE:
        return ("failure", OUT_OF_RANGE)
    lookup = revisions if revisions is not None else steps_revision
    entries = sorted(entry(r, lookup(r), r.record_id in unresolved) for r, *_ in attributed)
    coverage = {standing: 0 for standing in STANDINGS}
    for item in entries:
        coverage[item[3]] += 1
    if contributing:
        state = "partial" if len(entries) > coverage["contributing"] else "measured"
    elif not entries:
        state = "missing"
    else:
        state = next((s for s in ("failed", "quarantined", "policy-pending") if coverage[s]), "unresolved")
    if coverage["in-conflict"]:
        conditions.add("source-conflict")
    if any(item[3] == "contributing" and item[5] != "none" for item in entries):
        conditions.add("inferred-attribution")
    body = canonical_bytes({"steps": total}) if contributing else None
    evidence_bytes = canonical_bytes({
        "contract_version": "summary-contract@1",
        "evidence": [{"record_id": str(item[0]), "selection_id": str(item[1]),
                      "outcome_id": None if item[2] is None else str(item[2]), "standing": item[3],
                      "processor_version": item[4], "policy_identity": item[5]} for item in entries],
    })
    header_bytes = canonical_bytes({
        "contract_version": "summary-contract@1",
        "derivation_version": V1,
        "measure": "daily-steps",
        "record_type": "steps",
        "local_date": day.isoformat(),
        "processor_version": PV,
        "source_selection_policy": None if chosen is None else str(chosen.policy_id),
        "fallback_timezone_identities": sorted({item[5] for item in entries if item[5] not in (None, "none")}),
        "primary_state": state,
        "evidence_conditions": sorted(conditions),
        "coverage": coverage,
        "watermark": {
            "evidence_set_sha256": sha(evidence_bytes),
            "positions": [{"installation_id": p.installation_id, "sequence": str(p.sequence),
                           "receipt_time": time_text(p.receipt_time), "processed_at": time_text(p.processed_at)}
                          for p in sorted(positions, key=lambda p: p.installation_id)],
        },
        "body_sha256": None if body is None else sha(body),
    })
    return ("summary", header_bytes, evidence_bytes, body)


# ---- Reading results ----

def standings(summary: summary_contract.HealthSummary) -> dict[int, str]:
    return {int(item["record_id"]): item["standing"] for item in json.loads(summary.evidence_bytes)["evidence"]}


def total(summary: summary_contract.HealthSummary):
    return None if summary.body_bytes is None else json.loads(summary.body_bytes)["steps"]


def state_of(summary) -> tuple:
    return (summary.header.primary_state, summary.header.evidence_conditions, total(summary))


# ---- Generated days ----

OFFSETS = ("+00:00", "+05:30", "-08:00", "+14:00", "-12:00", "+05:45")
STATE_WEIGHTS = (("revision", 30), ("unmodeled", 1), ("policy-pending", 1), ("quarantine", 1),
                 ("failed-after-quarantine", 1), ("failed", 1), ("failed-after-revision", 1), ("conflict", 1))


def generated_day(seed: int, size: int, pending: bool = False) -> tuple[list[Rec], list[SelectionPolicy]]:
    """A seeded set of records around DAY: shared, touching, and identical quarter hours, midnight ends,
    crossings, offset changes, inferred offsets, several origins, and sometimes a policy."""
    rng = random.Random(seed)
    origins = rng.sample((ORIGIN_A, ORIGIN_B, ORIGIN_C), rng.choice((1, 1, 2, 3)))
    offsets = rng.sample(OFFSETS, rng.choice((1, 2)))
    states, weights = zip(*STATE_WEIGHTS)
    out = []
    for k in range(size):
        day = rng.choice((PREV, DAY, DAY, DAY, NEXT))
        offset = rng.choice(offsets)
        end_offset = offset if rng.random() < 0.85 else rng.choice(OFFSETS)
        if rng.random() < 0.15:
            start_minute = rng.choice((23 * 60, 23 * 60 + 45, 23 * 60 + 30))
            minutes = 24 * 60 - start_minute
        else:
            start_minute = rng.randrange(0, 96) * 15
            minutes = rng.choice((15, 15, 15, 30, 60, 1, 120, 600))
        local = datetime.combine(day, datetime.min.time()) + timedelta(minutes=start_minute)
        start = local - timedelta(seconds=offset_seconds(offset))
        end = start + timedelta(minutes=minutes)
        if end_offset != offset and rng.random() < 0.5:
            # An end exactly at local midnight under the end's own offset.
            end_local = datetime.combine(day + timedelta(days=1), datetime.min.time())
            end = end_local - timedelta(seconds=offset_seconds(end_offset))
            if end <= start:
                end = start + timedelta(minutes=minutes)
        state = rng.choices(states, weights)[0]
        if pending and rng.random() < 0.05:
            state = "pending"
        count = rng.choice((1, 7, 100, 4321, 1_000_000, rng.randrange(1, 1_000_001)))
        origin = rng.choice(origins)
        record_id = seed * 1000 + k + 1
        if rng.random() < 0.1:
            out.append(Rec(record_id, instant_text(start, None), instant_text(end, None), count, origin, None, None,
                           rng.choice(("Asia/Kolkata", "Pacific/Chatham")), state))
        else:
            out.append(Rec(record_id, instant_text(start, None), instant_text(end, None), count, origin, offset,
                           end_offset, None, state))
    policies = []
    roll = rng.random()
    if roll < 0.35:
        chosen = rng.sample(origins, rng.randrange(1, len(origins) + 1))
        first = rng.choice((None, PREV, DAY))
        last = rng.choice((None, DAY, NEXT))
        policies.append(policy(seed + 1, chosen, first, last))
    elif roll < 0.45:
        policies.append(policy(seed + 1, origins[:1], None, PREV - timedelta(days=1)))
    rng.shuffle(out)
    return out, policies


# ---- Upstream refusal stand-in (R14) ----

def refused_upstream(arguments_: dict, refusal: str = "summary-state-inconsistent"):
    """Run the derivation twice: once to count its calls to summary_contract.build_summary, then with a stand-in
    that refuses the last of them, from inside a handler for an exception carrying markers. Returns the failure
    raised, the number of calls, and the calls the second run made."""
    real = summary_contract.build_summary
    calls = []

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    with mock.patch.object(summary_contract, "build_summary", counting):
        derive_daily_steps(**arguments_)
    last = len(calls)
    seen = []

    def refusing(*args, **kwargs):
        seen.append(1)
        if len(seen) == last:
            try:
                raise ValueError(MARKER_ORIGIN, MARKER_COUNT, kwargs)
            except ValueError:
                raise summary_contract.SummaryContractFailure(refusal)
        return real(*args, **kwargs)

    with mock.patch.object(summary_contract, "build_summary", refusing):
        try:
            derive_daily_steps(**arguments_)
        except DailyStepsFailure as failure:
            return failure, last, len(seen)
    return None, last, len(seen)


# ---- Cross-process scenarios (R2) ----

def scenario_calls() -> list[tuple[str, dict]]:
    """Every call the cross-process tests make, built before any of them runs. Iterables are frozensets, so their
    order follows the hash seed, and each can be read more than once."""
    base = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("08:30"), w("09:00"), 17),
            rec(3, w("08:45"), w("09:15"), 9, ORIGIN_B), rec(4, w("23:00", PREV), w("01:00"), 50),
            rec(5, w("10:00"), w("10:30"), 12, ORIGIN_C, state="quarantine"),
            rec(6, w("23:00"), w("00:00", NEXT), 31, offset="+05:30"),
            rec(7, w("11:00"), w("11:15"), 8, zone="Asia/Kolkata"),
            rec(8, w("12:00"), w("12:30"), 3, ORIGIN_B, state="conflict")]
    combination = [policy(70, (ORIGIN_A, ORIGIN_B), PREV, NEXT), policy(71, (ORIGIN_C,), None, PREV)]

    def call(recs, policies=(), day=DAY, processor_version=PV, items=None):
        return dict(local_date=day, processor_version=processor_version,
                    evidence=frozenset(ev(r) for r in recs) if items is None else items,
                    policies=frozenset(policies), positions=frozenset(POSITIONS))

    calls = [("derive", call(base, combination)), ("derive", call(base)), ("derive", call(base, combination, NEXT)),
             ("derive", call(base, combination, PREV)), ("derive", call([]))]
    for seed in (3, 4, 5):
        recs, policies = generated_day(9000 + seed, 60)
        calls.append(("derive", call(recs, policies)))
    good = ev(base[0])
    calls += [
        ("derive", call([], items=[good, (1, 2)])),
        ("derive", call(base, processor_version="interpret-steps@2")),
        ("derive", call(base + [rec(9, w("13:00"), w("13:30"), 5, state="pending")])),
        ("derive", call(base) | {"positions": frozenset()}),
        ("derive", call(base, combination + [policy(72, (ORIGIN_A,), DAY, DAY)])),
        ("derive", call([], items=frozenset([dataclasses.replace(good, origin=ORIGIN_B)]))),
        ("upstream", call(base, combination)),
        ("window", {"local_date": DAY, "evidence": frozenset(ev(r) for r in base)}),
        ("window", {"local_date": DAY, "evidence": [good, "not evidence"]}),
    ]
    with widened_count():
        big = [rec(10, w("14:00"), w("14:30"), MARKER_BIG), rec(11, w("15:00"), w("15:30"), MARKER_BIG)]
        calls.append(("widened", call(big)))
    return calls


def scenario_text(calls=None) -> str:
    """Every scenario call's result, rendered as text for comparison across processes."""
    out = []
    for operation, given in (scenario_calls() if calls is None else calls):
        try:
            if operation == "derive":
                summary = derive_daily_steps(**given)
            elif operation == "widened":
                with widened_count():
                    summary = derive_daily_steps(**given)
            elif operation == "upstream":
                failure, _, _ = refused_upstream(given)
                out.append(None if failure is None else list(failure.args))
                continue
            else:
                out.append([d.isoformat() for d in evidence_window(**given)])
                continue
            out.append([summary.header_bytes.decode(), summary.evidence_bytes.decode(),
                        None if summary.body_bytes is None else summary.body_bytes.decode(),
                        summary.summary_sha256, repr(summary)])
        except DailyStepsFailure as failure:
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


class ScaleTimeout(BaseException):
    """Raised by the timer when the derivation runs past R16's limit."""


# ---- Health-data-free failures (R15) ----

def marker_recs() -> list[Rec]:
    """Valid records carrying every marker: a contributor, and two that overlap."""
    return [
        rec(MARKER_RECORD, w(MARKER_START), w("07:45"), MARKER_COUNT, MARKER_ORIGIN),
        rec(MARKER_RECORD + 1, w("08:00"), w("08:30"), MARKER_COUNT + 1, MARKER_ORIGIN, "+05:45"),
        rec(MARKER_RECORD + 2, w("08:15"), w("08:45"), MARKER_COUNT + 2, MARKER_ORIGIN, "+05:45"),
    ]


def marker_texts() -> tuple[str, ...]:
    texts = {MARKER_ORIGIN, MARKER_KIND, MARKER_START, str(epoch_ns(utc_text(w(MARKER_START), "+00:00"))),
             str(MARKER_BIG), str(2 * MARKER_BIG), MARKER_POLICY_DATE.isoformat()}
    texts.update(str(MARKER_COUNT + k) for k in range(3))
    texts.update(str(MARKER_RECORD + k) for k in range(4))
    return tuple(sorted(texts))


def failure_cases() -> list[tuple[str, str, str, dict]]:
    """Each failure among marker records: (name, operation, expected failure, keyword arguments)."""
    recs = marker_recs()
    items = [ev(r) for r in recs]
    first = items[0]
    marker_policy = SelectionPolicy(MARKER_RECORD + 3, "daily-steps", "steps", ((MARKER_KIND, MARKER_ORIGIN),),
                                    MARKER_POLICY_DATE, None)

    def given(extra=(), policies=(), **changes):
        out = arguments(items=items + list(extra), policies=policies)
        out.update(changes)
        return out

    def tampered_date(header):
        header["time"]["start"]["local_date"] = NEXT.isoformat()

    pending = ev(rec(MARKER_RECORD + 3, w("09:00"), w("09:30"), MARKER_COUNT, MARKER_ORIGIN, state="pending"))
    conflict = ev(rec(MARKER_RECORD + 3, w("09:00"), w("09:30"), MARKER_COUNT, MARKER_ORIGIN, state="conflict"))
    late_position = summary_contract.DeliveryPosition("installation-marker", MARKER_RECORD,
                                                      datetime(2026, 1, 15, 22, tzinfo=UTC),
                                                      datetime(2026, 1, 15, 21, tzinfo=UTC))
    with widened_count():
        big = [ev(rec(MARKER_RECORD + 3, w("10:00"), w("10:30"), MARKER_BIG, MARKER_ORIGIN)),
               ev(rec(MARKER_RECORD + 4, w("11:00"), w("11:30"), MARKER_BIG, MARKER_ORIGIN))]
    return [
        ("non-evidence element", "derive", INVALID, given([dataclasses.astuple(first)])),
        ("duck-typed element", "derive", INVALID,
         given([types.SimpleNamespace(**{f.name: getattr(first, f.name) for f in dataclasses.fields(first)})])),
        ("origin as bytes", "derive", INVALID, given([dataclasses.replace(
            ev(rec(MARKER_RECORD + 3, w("09:00"), w("09:30"), MARKER_COUNT, MARKER_ORIGIN)),
            origin=MARKER_ORIGIN.encode())])),
        ("repeated record", "derive", INVALID, given([dataclasses.replace(first)])),
        ("contradictory facts", "derive", INVALID, given([dataclasses.replace(
            conflict, outcome=StepsOutcome(MARKER_RECORD, "quarantine", PV, "none"))])),
        ("tampered local date", "derive", INVALID,
         given([dataclasses.replace(conflict, last_revision=edited(conflict.last_revision, tampered_date))])),
        ("tampered count", "derive", INVALID, given([dataclasses.replace(
            conflict, last_revision=rebodied(conflict.last_revision, b'{"count":%d}' % (MARKER_COUNT * 10**6)))])),
        ("two applicable policies", "derive", INVALID,
         given(policies=[policy(MARKER_RECORD, (MARKER_ORIGIN,)), policy(MARKER_RECORD + 1, (MARKER_ORIGIN,))])),
        ("foreign policy", "derive", INVALID, given(policies=[dataclasses.replace(marker_policy, measure="weight-series",
                                                                                 record_type="weight")])),
        ("unsupported processor", "derive", UNSUPPORTED, given(processor_version="interpret-steps@2")),
        ("mixed processor versions", "derive", INVALID, given([dataclasses.replace(
            conflict, selection_kind="projection",
            outcome=StepsOutcome(MARKER_RECORD, "quarantine", "interpret-steps@2", "none"))])),
        ("pending record", "derive", PENDING, given([pending])),
        ("refused positions", "derive", INVALID, given(positions=[late_position])),
        ("upstream defect", "upstream", INVARIANT, given()),
        ("total out of range", "widened", OUT_OF_RANGE, given(big)),
        ("mapping evidence", "derive", INVALID, given() | {"evidence": {item: MARKER_ORIGIN for item in items}}),
        ("non-iterable evidence", "derive", INVALID, given() | {"evidence": first}),
        ("datetime local date", "derive", INVALID, given(local_date=datetime(2026, 1, 15, 7, 31))),
        ("window element", "window", INVALID, {"local_date": DAY, "evidence": items + [dataclasses.astuple(first)]}),
    ]


def referents(value) -> list:
    """The objects `value` holds, for the kinds of holder the walker can open (R15).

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


# Shared vocabulary that an implementation's own constants may be, so it is not counted as input.
VOCABULARY = frozenset({PV, HC, "none", "revision", "unmodeled", "policy-pending", "quarantine", "projection",
                        "conflict", "daily-steps", "steps"})


def input_objects(given: dict) -> set[int]:
    """Identities of the arguments, their elements, and their non-trivial field values, at any depth."""
    objects = []

    def add(value, depth: int = 0) -> None:
        if value is None or isinstance(value, bool) or depth > 8:
            return
        if isinstance(value, int):
            if abs(value) > 256:
                objects.append(value)
            return
        if isinstance(value, str):
            if value not in VOCABULARY:
                objects.append(value)
            return
        objects.append(value)
        if isinstance(value, (bytes, date)):
            return
        if dataclasses.is_dataclass(value):
            for f in dataclasses.fields(value):
                add(getattr(value, f.name), depth + 1)
        elif isinstance(value, dict):
            for key, item in value.items():
                add(key, depth + 1)
                add(item, depth + 1)
        elif isinstance(value, (list, tuple, set, frozenset)):
            for item in value:
                add(item, depth + 1)
        elif isinstance(value, types.SimpleNamespace):
            for item in vars(value).values():
                add(item, depth + 1)

    for value in given.values():
        add(value)
    return {id(item) for item in objects}


# ---- Checks ----

class Checks(unittest.TestCase):
    maxDiff = None

    def check_summary(self, result, expected: tuple, readable: bool = True) -> None:
        self.assertEqual(expected[0], "summary", f"the model expects {expected!r}")
        _, header, evidence, body = expected
        self.assertIs(type(result), summary_contract.HealthSummary)
        if readable:
            self.assertEqual(json.loads(result.header_bytes), json.loads(header))
            self.assertEqual(json.loads(result.evidence_bytes), json.loads(evidence))
        self.assertEqual(result.header_bytes, header)
        self.assertEqual(result.evidence_bytes, evidence)
        self.assertEqual(result.body_bytes, body)
        self.assertEqual(result.summary_sha256, sha(header))
        self.assertEqual(result.header.body_sha256, None if body is None else sha(body))

    def derived(self, recs, policies=(), day: date = DAY, positions=POSITIONS, *, items=None, given_policies=None,
                given_positions=None):
        """Derive, compare every byte with the model, and return the summary."""
        recs = list(recs)
        expected = model(day, recs, policies, positions)
        result = derive_daily_steps(
            local_date=day, processor_version=PV, evidence=[ev(r) for r in recs] if items is None else items,
            policies=list(policies) if given_policies is None else given_policies,
            positions=list(positions) if given_positions is None else given_positions)
        self.check_summary(result, expected)
        return result

    def outcome(self, recs, policies=(), day: date = DAY):
        """Derive and compare with the model, whether it gives a summary or a failure."""
        expected = model(day, list(recs), policies)
        if expected[0] == "failure":
            self.refused(expected[1], arguments(recs, policies, day))
            return None
        return self.derived(recs, policies, day)

    def refused(self, name: str, given: dict) -> None:
        with self.assertRaises(DailyStepsFailure) as caught:
            derive_daily_steps(**given)
        self.assertIs(type(caught.exception), DailyStepsFailure)
        self.assertEqual(caught.exception.args, (name,))

    def window_refused(self, local_date, evidence) -> None:
        with self.assertRaises(DailyStepsFailure) as caught:
            evidence_window(local_date=local_date, evidence=evidence)
        self.assertIs(type(caught.exception), DailyStepsFailure)
        self.assertEqual(caught.exception.args, (INVALID,))

    def assert_marker_free(self, text: str) -> None:
        for marker in marker_texts():
            self.assertNotIn(marker, text)


# ---- R1 ----

class R1GovernedScopeContract(unittest.TestCase):
    def test_contract_shape_and_dependencies(self) -> None:
        self.assertEqual((CONTRACT["contract_schema"], CONTRACT["scope"], CONTRACT["version"], CONTRACT["kind"]),
                         (1, "derive-daily-steps", "1", "leaf"))
        self.assertEqual(CONTRACT["dependencies"], [{"scope": "summary-contract", "version": "1"},
                                                    {"scope": "interpret-steps", "version": "1"}])
        self.assertEqual([(item["name"], item["outcome"]) for item in CONTRACT["named_failures"]], [
            ("daily-steps-input-invalid", "invariant-refusal"),
            ("daily-steps-processor-unsupported", "refusal"),
            ("daily-steps-evidence-pending", "retryable"),
            ("daily-steps-invariant-violated", "invariant-refusal"),
            ("daily-steps-total-out-of-range", "refusal"),
        ])
        self.assertEqual([item["name"] for item in CONTRACT["inputs"]],
                         ["local_date", "processor_version", "steps_evidence", "source_selection_policies",
                          "watermark_positions"])
        self.assertEqual({item["mode"] for item in CONTRACT["inputs"]}, {"pure"})
        self.assertEqual(CONTRACT["observable_effects"], [])
        oracle = CONTRACT["acceptance_oracle"]
        self.assertEqual(oracle["specification"], "packs/derive-daily-steps-1.spec.md")
        self.assertEqual(oracle["executable_tests"], {"python": "tests/acceptance/test_derive_daily_steps_1.py"})
        self.assertEqual(oracle["runner"], "tests/acceptance/run_derive_daily_steps_1.sh")
        self.assertEqual(oracle["languages"], ["python"])

    def test_effects_declaration_is_empty(self) -> None:
        self.assertEqual(EFFECTS, {"effects_format": 1, "effects": []})

    def test_scope_map_row_does_not_contradict_contract(self) -> None:
        row = next(line for line in SCOPE_MAP.splitlines() if line.startswith("| `derive-daily-steps` |"))
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        self.assertEqual(cells[1], "leaf")
        self.assertEqual(set(re.findall(r"`([a-z0-9-]+)`", cells[-1])),
                         {item["scope"] for item in CONTRACT["dependencies"]})
        # Decision 14: any primary state; Decisions 1, 4, and 3: crossing, overlapping, and unselected intervals.
        self.assertIn("any summary-contract primary state", row)
        for phrase in ("day-crossing", "overlapping", "unresolved", "exact Steps total"):
            self.assertIn(phrase, row)


# ---- R2 ----

class R2PureDeterministicOrderIndependent(Checks):
    def test_result_ignores_input_order(self) -> None:
        small = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("08:30"), w("09:00"), 17),
                 rec(3, w("08:45"), w("09:15"), 9, ORIGIN_B), rec(4, w("23:00", PREV), w("01:00"), 50),
                 rec(5, w("10:00"), w("10:30"), 12, ORIGIN_B, state="failed")]
        policies = [policy(70, (ORIGIN_A, ORIGIN_B), PREV, DAY), policy(71, (ORIGIN_A,), NEXT, None),
                    policy(72, (ORIGIN_B,), None, PREV - timedelta(days=1))]
        first = self.derived(small, policies)
        for order in itertools.permutations(small):
            for policy_order in (policies, policies[::-1], policies[1:] + policies[:1]):
                result = derive_daily_steps(**arguments(order, policy_order))
                self.assertEqual(result, first)
                self.assertEqual(result.header_bytes, first.header_bytes)
                self.assertEqual(result.evidence_bytes, first.evidence_bytes)
        for seed in range(8):
            recs, day_policies = generated_day(100 + seed, 80)
            expected = self.outcome(recs, day_policies)
            rng = random.Random(seed)
            for _ in range(4):
                shuffled = list(recs)
                rng.shuffle(shuffled)
                self.assertEqual(derive_daily_steps(**arguments(shuffled, day_policies)), expected)
            items = [ev(r) for r in recs]
            for given in (tuple(items), iter(items), (item for item in items), frozenset(items),
                          list(reversed(items)), [dataclasses.replace(item) for item in items]):
                result = derive_daily_steps(local_date=DAY, processor_version=PV, evidence=given,
                                            policies=iter(day_policies), positions=(p for p in POSITIONS))
                self.assertEqual(result, expected)
                self.assertEqual(result.header_bytes, expected.header_bytes)
        # Positions in any order give one watermark.
        self.assertEqual(self.derived(small, policies, positions=POSITIONS[::-1]), first)

    def test_result_ignores_hash_seed_and_host_timezone(self) -> None:
        expected = scenario_text()
        code = "import test_derive_daily_steps_1 as t; print(t.scenario_text())"
        for settings in (
            {"TZ": "America/Los_Angeles", "LC_ALL": "C", "LANG": "C", "PYTHONHASHSEED": "1"},
            {"TZ": "Asia/Kolkata", "LC_ALL": "en_US.UTF-8", "LANG": "en_US.UTF-8", "PYTHONHASHSEED": "2"},
            {"TZ": "Pacific/Chatham", "LC_ALL": "de_DE.UTF-8", "LANG": "de_DE.UTF-8", "PYTHONHASHSEED": "3"},
        ):
            with self.subTest(**settings):
                stdout, _ = run_python(code, settings)
                self.assertEqual(stdout.strip().splitlines()[-1], expected)

    def test_derive_reads_no_clock_or_io(self) -> None:
        scenario_text()
        code = r"""
import json, os, sys, time, logging, zoneinfo
# Modules an implementation commonly needs are imported first, and the published modules this unit uses.
import hashlib, re, decimal, fractions, dataclasses, typing, collections, functools, itertools, math, unicodedata
import copy, enum, struct, base64, datetime, string, operator, bisect, heapq, io, traceback, types, inspect
import contextlib, pathlib, sqlite3, shutil, importlib.resources, collections.abc, numbers, codecs, unittest
import locale, calendar, _strptime, json.decoder, json.encoder, binascii, textwrap, weakref, array, ipaddress
import random, signal, subprocess, statistics, unittest.mock
import activity_tracker_portal.summary_contract, activity_tracker_portal.interpret_steps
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
import activity_tracker_portal.derive_daily_steps as module
import test_derive_daily_steps_1 as t
# Every input is built, through the published processor, before the calls begin.
calls = t.scenario_calls()
# Both the text mapping and, where the platform has one, the bytes mapping are guarded, so os.getenv and
# os.getenvb are covered too.
original = os.environ
os.environ = Environ(original)
original_bytes = os.environb if os.supports_bytes_environ else None
if original_bytes is not None:
    os.environb = Environ(original_bytes)
phase[0] = "calls"
first = t.scenario_text(calls)
second = t.scenario_text(calls)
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
        self.assertEqual(json.loads(stdout), {"events": [], "clock": [], "environment": [], "logs": [], "same": True,
                                              "expected": True})

    def test_input_is_not_mutated(self) -> None:
        recs, policies = generated_day(31, 120)
        recs.append(rec(9_999, w("23:00"), w("00:00", NEXT), 5))
        items = [ev(r) for r in recs]
        given = list(items)
        given_policies = list(policies)
        positions = list(POSITIONS)
        before = ([(id(item), repr(dataclasses.astuple(item))) for item in given],
                  [(id(p), repr(dataclasses.astuple(p))) for p in given_policies],
                  [(id(p), repr(dataclasses.astuple(p))) for p in positions])
        result = self.derived(recs, policies, items=given, given_policies=given_policies, given_positions=positions)
        after = ([(id(item), repr(dataclasses.astuple(item))) for item in given],
                 [(id(p), repr(dataclasses.astuple(p))) for p in given_policies],
                 [(id(p), repr(dataclasses.astuple(p))) for p in positions])
        self.assertEqual(after, before)
        # The caller's positions are values the summary copies, never objects it keeps.
        for position in result.header.watermark.positions:
            self.assertFalse(any(position is p for p in positions))
        frozen = tuple(items)
        derive_daily_steps(local_date=DAY, processor_version=PV, evidence=frozen, policies=tuple(policies),
                           positions=POSITIONS)
        self.assertEqual(frozen, tuple(ev(r) for r in recs))
        window_items = list(items)
        evidence_window(local_date=DAY, evidence=window_items)
        self.assertEqual(window_items, items)

    def test_values_are_frozen(self) -> None:
        revision = StepsRevision(12, 11, PV, "none", b"{}", b'{"count":1}')
        outcome = StepsOutcome(12, "revision", PV, "none")
        values = (
            revision,
            outcome,
            StepsEvidence(1, HC, ORIGIN_A, 11, "projection", outcome, False, revision),
            SelectionPolicy(70, "daily-steps", "steps", ((HC, ORIGIN_A),), None, DAY),
        )
        expected_fields = {
            StepsRevision: ["outcome_id", "selection_id", "processor_version", "policy_identity", "header_bytes",
                            "body_bytes"],
            StepsOutcome: ["outcome_id", "kind", "processor_version", "policy_identity"],
            StepsEvidence: ["record_id", "source_system_kind", "origin", "selection_id", "selection_kind", "outcome",
                            "job_failed", "last_revision"],
            SelectionPolicy: ["policy_id", "measure", "record_type", "origins", "first_date", "last_date"],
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
                self.assertEqual(hash(value), hash(dataclasses.replace(value)))
        self.assertTrue(issubclass(DailyStepsFailure, Exception))
        for name in FAILURES:
            self.assertEqual(DailyStepsFailure(name).args, (name,))


# ---- R3 ----

class R3Constants(unittest.TestCase):
    def test_constants_are_exact(self) -> None:
        self.assertEqual(DERIVATION_VERSION, "derive-daily-steps@1")
        self.assertEqual((MEASURE, RECORD_TYPE), ("daily-steps", "steps"))
        self.assertEqual(PROCESSOR_VERSION, "interpret-steps@1")
        self.assertEqual(PROCESSOR_VERSION, interpret_steps.PROCESSOR.processor_version)
        self.assertIs(type(WINDOW_DAYS), int)
        self.assertEqual(WINDOW_DAYS, 0)
        self.assertEqual(FAILURES, ("daily-steps-input-invalid", "daily-steps-processor-unsupported",
                                    "daily-steps-evidence-pending", "daily-steps-invariant-violated",
                                    "daily-steps-total-out-of-range"))
        self.assertEqual(FAILURES, tuple(item["name"] for item in CONTRACT["named_failures"]))
        self.assertIs(type(FAILURES), tuple)
        for value in (DERIVATION_VERSION, MEASURE, RECORD_TYPE, PROCESSOR_VERSION, *FAILURES):
            self.assertIs(type(value), str)
        self.assertIn(RECORD_TYPE, summary_contract.MEASURES[MEASURE])


# ---- R4 ----

class R4InputValidation(Checks):
    def test_evidence_window_is_exact(self) -> None:
        recs = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("23:00", PREV), w("01:00"), 9),
                rec(3, w("08:00", NEXT), w("09:00", NEXT), 5, ORIGIN_B, state="pending"),
                rec(4, w("23:00"), w("00:00", NEXT), 7, state="conflict"),
                rec(5, w("08:00", PREV - timedelta(days=30)), w("09:00", PREV - timedelta(days=30)), 3)]
        for day in (DAY, PREV, NEXT, date(2000, 3, 1), date(1, 1, 1), date(9999, 12, 31)):
            for evidence in ([], [ev(r) for r in recs], iter([ev(r) for r in recs]), frozenset(ev(r) for r in recs),
                             (ev(r) for r in recs[:1])):
                with self.subTest(day=day.isoformat(), evidence=type(evidence).__name__):
                    window = evidence_window(local_date=day, evidence=evidence)
                    self.assertIs(type(window), tuple)
                    self.assertEqual(window, (day - timedelta(days=WINDOW_DAYS), day + timedelta(days=WINDOW_DAYS)))
                    self.assertEqual(window, (day, day))
                    self.assertEqual([type(item) for item in window], [date, date])
        good = [ev(r) for r in recs]
        for bad_day in (datetime(2026, 1, 15), "2026-01-15", None, 20260115, DAY.toordinal()):
            with self.subTest(local_date=repr(bad_day)):
                self.window_refused(bad_day, good)
        tampered = edited(good[0].last_revision, lambda header: header["time"]["start"].update(
            local_date=PREV.isoformat()))
        for bad in ("evidence", b"evidence", None, 5, good[0], {good[0]: 1}, {},
                    good + [dataclasses.astuple(good[0])], good + [None],
                    good + [dataclasses.replace(good[0], record_id=0)],
                    good + [dataclasses.replace(good[1])],
                    good[:3] + [dataclasses.replace(good[3], outcome=StepsOutcome(46, "quarantine", PV, "none"))]
                    + good[4:],
                    good[1:] + [dataclasses.replace(good[0], last_revision=tampered)]):
            with self.subTest(evidence=type(bad).__name__):
                self.window_refused(DAY, bad)

    def test_each_field_domain_is_checked(self) -> None:
        base_recs = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("09:00"), w("09:30"), 7)]
        base = [ev(r) for r in base_recs]
        self.derived(base_recs)
        on_rec = rec(4, w("10:00"), w("10:30"), 9, state="quarantine")
        off_rec = rec(5, w("10:00", NEXT), w("10:30", NEXT), 9, state="quarantine")
        self.derived(base_recs + [on_rec, off_rec])
        revision = base[0].last_revision
        outcome = base[0].outcome
        item_bad = {
            "record_id": (0, -1, True, 4.0, "4", None),
            "source_system_kind": ("", None, HC.encode(), 1),
            "origin": ("", None, ORIGIN_A.encode(), 1, (ORIGIN_A,)),
            "selection_id": (0, -3, True, 45.0, "45", None),
            "selection_kind": ("", "Projection", "revision", "selection", None, 1),
            "outcome": ("quarantine", 1, (46, "quarantine", PV, "none"), revision),
            "job_failed": (0, 1, None, "false"),
            "last_revision": (None, outcome, dataclasses.astuple(revision)),
        }
        outcome_bad = {
            "outcome_id": (0, -1, True, None, "46", 46.0),
            "kind": ("", "Quarantine", "quarantined", "pending", "conflict", "canonical-revision", None),
            "processor_version": ("", None, 1, PV.encode()),
            "policy_identity": ("", None, 1, b"none"),
        }
        revision_bad = {
            "outcome_id": (0, -1, True, None, "42"),
            "selection_id": (0, -1, False, None, "41"),
            "processor_version": ("", None, 1),
            "policy_identity": ("", None, 1),
            "header_bytes": (b"", None, bytearray(revision.header_bytes), revision.header_bytes.decode(),
                             memoryview(revision.header_bytes)),
            "body_bytes": (b"", None, bytearray(revision.body_bytes), revision.body_bytes.decode()),
        }
        for where, target_rec in (("on the date", on_rec), ("off the date", off_rec)):
            target = ev(target_rec)
            changed_items = []
            for name, values in item_bad.items():
                changed_items += [(f"{name}={value!r}", dataclasses.replace(target, **{name: value})) for value in values]
            for name, values in outcome_bad.items():
                changed_items += [(f"outcome.{name}={value!r}", dataclasses.replace(
                    target, outcome=dataclasses.replace(target.outcome, **{name: value}))) for value in values]
            for name, values in revision_bad.items():
                changed_items += [(f"last_revision.{name}={value!r}", dataclasses.replace(
                    target, last_revision=dataclasses.replace(target.last_revision, **{name: value})))
                    for value in values]
            for label, changed in changed_items:
                with self.subTest(where, field=label[:80]):
                    self.refused(INVALID, arguments(items=base + [changed]))
                    self.refused(INVALID, arguments(items=[changed] + base))
                    self.window_refused(DAY, base + [changed])
        # The other arguments.
        for value in (datetime(2026, 1, 15), "2026-01-15", None, 20260115, DAY.toordinal()):
            with self.subTest(local_date=repr(value)):
                self.refused(INVALID, arguments(base_recs) | {"local_date": value})
        for value in ("", None, 1, PV.encode(), (PV,)):
            with self.subTest(processor_version=repr(value)):
                self.refused(INVALID, arguments(base_recs) | {"processor_version": value})
        good = {"evidence": base, "policies": [policy(70, (ORIGIN_A,))], "positions": list(POSITIONS)}
        element = {"evidence": base[0], "policies": good["policies"][0], "positions": POSITIONS[0]}
        for name in ("evidence", "policies", "positions"):
            wrong_elements = (None, 5, "element", dataclasses.astuple(element[name]),
                              types.SimpleNamespace(**{f.name: getattr(element[name], f.name)
                                                       for f in dataclasses.fields(element[name])}),
                              base[1] if name != "evidence" else good["policies"][0])
            for bare in ("iterable", b"iterable", None, 5, element[name], {element[name]: 1}, {},
                         collections.OrderedDict()):
                with self.subTest(argument=name, bare=type(bare).__name__):
                    self.refused(INVALID, arguments(base_recs) | {name: bare})
            for wrong in wrong_elements:
                with self.subTest(argument=name, element=type(wrong).__name__):
                    self.refused(INVALID, arguments(base_recs) | {name: list(good[name]) + [wrong]})
                    self.refused(INVALID, arguments(base_recs) | {name: [wrong] + list(good[name])})
        # A bad item is found anywhere in a large input.
        many = [rec(100 + k, w(f"{k // 60:02d}:{k % 60:02d}:00"), w(f"{k // 60:02d}:{k % 60:02d}:30"), k + 1)
                for k in range(600)]
        items = [ev(r) for r in many]
        self.derived(many)
        self.refused(INVALID, arguments(items=items + [dataclasses.replace(items[0], job_failed=None)]))
        # The edges of each domain are accepted.
        self.derived([rec(2**70, w("08:00"), w("08:30"), 1_000_000, "org.synthetic.é"),
                      rec(1, w("09:00"), w("09:30"), 1, "org.synthetic.é")], [policy(2**64, ("org.synthetic.é",))])

    def test_repeated_record_or_policy_is_refused(self) -> None:
        a = rec(1, w("08:00"), w("08:30"), 4321)
        others = [rec(2, w("09:00"), w("09:30"), 7), rec(3, w("10:00"), w("10:30"), 8)]
        repeats = (
            ev(a),
            dataclasses.replace(ev(a)),
            ev(rec(1, w("11:00"), w("11:30"), 5)),
            ev(rec(1, w("11:00", NEXT), w("11:30", NEXT), 5)),
            ev(dataclasses.replace(a, state="conflict")),
            ev(rec(1, w("11:00"), w("11:30"), 5, ORIGIN_B, state="quarantine")),
        )
        for repeat in repeats:
            with self.subTest(repeat=repr(repeat)[:60]):
                self.refused(INVALID, arguments(items=[ev(a), repeat]))
                self.refused(INVALID, arguments(items=[ev(others[0]), ev(a), ev(others[1]), repeat]))
                self.window_refused(DAY, [ev(a), repeat])
        off_a, off_b = rec(5, w("08:00", NEXT), w("08:30", NEXT)), rec(5, w("09:00", NEXT), w("09:30", NEXT))
        self.refused(INVALID, arguments([a, off_a, off_b]))
        one = policy(70, (ORIGIN_A,))
        for repeat in (one, dataclasses.replace(one), policy(70, (ORIGIN_B,), NEXT, NEXT),
                       policy(70, (ORIGIN_A,), None, PREV)):
            with self.subTest(policy=repr(repeat)):
                self.refused(INVALID, arguments([a], [one, repeat]))
        self.refused(INVALID, arguments([a], [policy(71, (ORIGIN_A,), NEXT, NEXT), policy(71, (ORIGIN_A,), NEXT, NEXT)]))
        # Distinct records and policies are accepted.
        self.derived([a] + others, [one, policy(71, (ORIGIN_B,), None, PREV)])

    def test_contradictory_facts_are_refused(self) -> None:
        for where, day in (("on the date", DAY), ("off the date", NEXT)):
            r = rec(1, w("08:00", day), w("08:30", day), 4321)
            good = ev(r)
            conflict = ev(dataclasses.replace(r, state="conflict"))
            failed = ev(dataclasses.replace(r, state="failed-after-revision"))
            s1, o1, s2, o2 = ids(r)
            cases = {
                "conflict with a revision outcome": dataclasses.replace(
                    conflict, outcome=StepsOutcome(o1, "revision", PV, "none")),
                "conflict with a quarantine": dataclasses.replace(
                    conflict, outcome=StepsOutcome(o2, "quarantine", PV, "none")),
                "conflict with an unmodeled outcome": dataclasses.replace(
                    conflict, outcome=StepsOutcome(o2, "unmodeled", PV, "none")),
                "conflict with a policy-pending outcome": dataclasses.replace(
                    conflict, outcome=StepsOutcome(o2, "policy-pending", PV, "none")),
                "conflict with a failed job": dataclasses.replace(conflict, job_failed=True),
                "revision outcome that is not the last revision": dataclasses.replace(
                    good, outcome=dataclasses.replace(good.outcome, outcome_id=o1 + 100)),
                "failed revision outcome that is not the last revision": dataclasses.replace(
                    failed, outcome=dataclasses.replace(failed.outcome, outcome_id=o2)),
                "revision outcome on another selection": dataclasses.replace(good, selection_id=s2),
                "revision outcome with another policy identity": dataclasses.replace(
                    good, outcome=dataclasses.replace(good.outcome, policy_identity=FALLBACK_IDENTITY)),
                "origin that disagrees with the bytes": dataclasses.replace(good, origin=ORIGIN_B),
                "kind that disagrees with the bytes": dataclasses.replace(good, source_system_kind=KIND_B),
                "record that disagrees with the bytes": dataclasses.replace(good, record_id=2),
            }
            others = [ev(rec(3, w("09:00"), w("09:30"), 7)), ev(rec(4, w("10:00"), w("10:30"), 8))]
            for name, item in cases.items():
                with self.subTest(where, case=name):
                    self.refused(INVALID, arguments(items=[item]))
                    self.refused(INVALID, arguments(items=others + [item]))
                    self.window_refused(DAY, others + [item])
            # The consistent forms of the same facts are accepted.
            self.derived([r, dataclasses.replace(rec(5, w("11:00"), w("11:30"), 3), state="conflict"),
                          rec(6, w("12:00"), w("12:30"), 2, state="failed-after-revision")], day=DAY)

    def test_foreign_or_malformed_policy_is_refused(self) -> None:
        recs = [rec(1, w("08:00"), w("08:30"), 4321)]
        bad = {
            "policy_id": (0, -1, True, "70", None, 70.0),
            "measure": ("heart-rate-summary", "weight-series", "", None, "Daily-Steps"),
            "record_type": ("heart-rate", "weight", "", None, "Steps"),
            "origins": ((), [(HC, ORIGIN_A)], ((HC, ORIGIN_A), (HC, ORIGIN_A)), ((HC,),), ((HC, ORIGIN_A, "x"),),
                        (("", ORIGIN_A),), ((HC, ""),), ((HC, 1),), ((None, ORIGIN_A),), ([HC, ORIGIN_A],),
                        ((HC.encode(), ORIGIN_A.encode()),), "origins", None, frozenset({(HC, ORIGIN_A)})),
            "first_date": (datetime(2026, 1, 1), "2026-01-01", 5),
            "last_date": (datetime(2026, 2, 1), "2026-02-01", 5),
        }
        for where, (first, last) in (("including the date", (PREV, NEXT)), ("off the date", (NEXT, None))):
            good = policy(70, (ORIGIN_A,), first, last)
            self.derived(recs, [good])
            for name, values in bad.items():
                for value in values:
                    with self.subTest(where, field=name, value=repr(value)[:60]):
                        changed = dataclasses.replace(good, **{name: value})
                        self.refused(INVALID, arguments(recs, [changed]))
                        self.refused(INVALID, arguments(recs, [policy(71, (ORIGIN_B,), None, PREV - timedelta(1)),
                                                               changed]))
            for later, earlier in ((NEXT, DAY), (DAY, PREV), (date(2026, 3, 1), date(2026, 2, 28))):
                with self.subTest(where, first=later.isoformat(), last=earlier.isoformat()):
                    self.refused(INVALID, arguments(recs, [dataclasses.replace(good, first_date=later,
                                                                               last_date=earlier)]))
        # A policy for one date, open ends, and the same pair under another kind are accepted.
        self.derived(recs, [policy(70, (ORIGIN_A,), DAY, DAY)])
        self.derived(recs, [SelectionPolicy(70, "daily-steps", "steps", ((HC, ORIGIN_A), (KIND_B, ORIGIN_A)),
                                            None, None)])

    def test_two_applicable_policies_are_refused(self) -> None:
        recs = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("09:00"), w("09:30"), 9, ORIGIN_B)]
        pairs = (
            ((None, None), (None, None)),
            ((None, DAY), (DAY, None)),
            ((PREV, NEXT), (DAY, DAY)),
            ((DAY, DAY), (DAY, DAY)),
            ((None, NEXT), (PREV, None)),
        )
        for (f1, l1), (f2, l2) in pairs:
            for origins in (((ORIGIN_A,), (ORIGIN_A,)), ((ORIGIN_A,), (ORIGIN_B,)), ((ORIGIN_A, ORIGIN_B), (ORIGIN_C,))):
                with self.subTest(first=(f1, l1), second=(f2, l2), origins=origins):
                    both = [policy(70, origins[0], f1, l1), policy(71, origins[1], f2, l2)]
                    self.refused(INVALID, arguments(recs, both))
                    self.refused(INVALID, arguments((), both))
                    self.refused(INVALID, arguments(recs, both + [policy(72, (ORIGIN_C,), NEXT, NEXT)]))
        # Policies that meet the date one at a time are accepted, and two that overlap elsewhere are ignored.
        for given in ([policy(70, (ORIGIN_A,), None, PREV), policy(71, (ORIGIN_B,), DAY, None)],
                      [policy(70, (ORIGIN_A,), None, DAY), policy(71, (ORIGIN_B,), NEXT, None)],
                      [policy(70, (ORIGIN_A,), NEXT, None), policy(71, (ORIGIN_B,), NEXT, NEXT)],
                      [policy(70, (ORIGIN_A,), None, PREV), policy(71, (ORIGIN_B,), PREV, PREV),
                       policy(72, (ORIGIN_A, ORIGIN_B), DAY, DAY)]):
            with self.subTest(policies=[p.policy_id for p in given]):
                self.derived(recs, given)

    def test_evidence_and_policies_off_the_date_are_ignored(self) -> None:
        on = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("09:00"), w("09:30"), 7),
              rec(3, w("10:00"), w("10:30"), 5, state="quarantine")]
        off = [
            rec(10, w("08:00", NEXT), w("08:30", NEXT), 11, ORIGIN_B),
            rec(11, w("08:00", PREV), w("08:30", PREV), 12, ORIGIN_C, state="pending"),
            rec(12, w("08:00", NEXT), w("08:30", NEXT), 13, state="conflict"),
            rec(13, w("08:00", NEXT), w("08:30", NEXT), 14, ORIGIN_B, state="failed"),
            rec(14, w("22:00", PREV - timedelta(days=1)), w("02:00", PREV), 15),
            rec(15, w("23:00", PREV), w("00:00"), 16, ORIGIN_B),
            rec(16, w("00:00", NEXT), w("00:30", NEXT), 17, ORIGIN_C, state="pending"),
            rec(17, w("08:10", NEXT), w("08:20", NEXT), 18),
            rec(18, w("01:00", NEXT), w("02:00", NEXT), 19, ORIGIN_B, "+05:30"),
        ]
        alone = self.derived(on)
        with_off = self.derived(on + off)
        self.assertEqual(with_off, alone)
        self.assertEqual((with_off.header_bytes, with_off.evidence_bytes, with_off.body_bytes),
                         (alone.header_bytes, alone.evidence_bytes, alone.body_bytes))
        self.assertEqual(set(standings(with_off)), {1, 2, 3})
        # One read for three dates feeds each of them; the pending record off DAY is refused only on its own date.
        self.assertEqual(set(standings(self.derived(on + off[:1] + off[2:6] + off[7:], day=NEXT))),
                         {10, 12, 13, 17, 18})
        self.refused(PENDING, arguments(on + off, day=PREV))
        self.refused(PENDING, arguments(on + off, day=NEXT))
        # Policies that do not include the date are ignored: no policy in the header, and no origin is excluded.
        ignored = [policy(70, (ORIGIN_B,), None, PREV), policy(71, (ORIGIN_C,), NEXT, None),
                   policy(72, (ORIGIN_B,), PREV, PREV), policy(73, (ORIGIN_C,), NEXT, NEXT + timedelta(days=9))]
        result = self.derived(on + off, ignored)
        self.assertEqual(result.header_bytes, alone.header_bytes)
        self.assertIsNone(result.header.source_selection_policy)

    def test_empty_evidence_is_missing(self) -> None:
        for given in ([], (), iter(()), frozenset(), (item for item in ())):
            with self.subTest(given=type(given).__name__):
                result = self.derived([], items=given)
                self.assertEqual(result.header.primary_state, "missing")
                self.assertEqual(result.header.evidence_conditions, ())
                self.assertIsNone(result.body_bytes)
                self.assertEqual(json.loads(result.evidence_bytes)["evidence"], [])
        covered = self.derived([], [policy(70, (ORIGIN_A,), PREV, NEXT)])
        self.assertEqual((covered.header.primary_state, covered.header.source_selection_policy), ("missing", 70))
        off_only = self.derived([rec(1, w("08:00", NEXT), w("08:30", NEXT), 4321),
                                 rec(2, w("08:00", PREV), w("08:30", PREV), 4321, state="pending")])
        self.assertEqual(off_only, self.derived([]))
        excluded = self.derived([rec(1, w("08:00"), w("08:30"), 4321, ORIGIN_B),
                                 rec(2, w("09:00"), w("09:30"), 9, ORIGIN_B, state="pending")],
                                [policy(70, (ORIGIN_A,))])
        self.assertEqual((excluded.header.primary_state, standings(excluded)), ("missing", {}))


# ---- R5 ----

def with_version(revision: StepsRevision, version: str) -> StepsRevision:
    """A revision whose field and header both name another processor version."""
    return dataclasses.replace(edited(revision, lambda header: header.update(processor_version=version)),
                               processor_version=version)


class R5SupportedProcessorVersion(Checks):
    def test_only_interpret_steps_1_is_supported(self) -> None:
        recs = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("09:00"), w("09:30"), 9, state="quarantine")]
        other = "interpret-steps@2"
        at_other = []
        for r in recs:
            item = ev(r)
            revision = with_version(item.last_revision, other)
            at_other.append(dataclasses.replace(item, last_revision=revision, outcome=dataclasses.replace(
                item.outcome, processor_version=other)))
        for version in (other, "interpret-steps@0", "interpret-steps@10", "interpret-heart-rate@1",
                        "interpret-source-projection@1", "derive-daily-steps@1", "Interpret-Steps@1",
                        "interpret-steps@1 ", "interpret-steps"):
            with self.subTest(version=version):
                self.refused(UNSUPPORTED, arguments(processor_version=version))
                self.refused(UNSUPPORTED, arguments(recs, processor_version=version))
                self.refused(UNSUPPORTED, arguments(items=at_other, processor_version=version))
                self.refused(UNSUPPORTED, arguments(recs, [policy(70, (ORIGIN_A,))], processor_version=version))
        self.derived(recs)

    def test_mixed_processor_versions_are_refused(self) -> None:
        for where, day in (("on the date", DAY), ("off the date", NEXT)):
            revision_rec = rec(1, w("08:00", day), w("08:30", day), 4321)
            quarantine_rec = rec(2, w("09:00", day), w("09:30", day), 9, state="quarantine")
            others = [ev(rec(3, w("10:00"), w("10:30"), 7))]
            good, quarantined = ev(revision_rec), ev(quarantine_rec)
            cases = {}
            for version in ("interpret-steps@2", "interpret-source-projection@1", "interpret-heart-rate@1"):
                cases[f"quarantine outcome under {version}"] = dataclasses.replace(
                    quarantined, outcome=dataclasses.replace(quarantined.outcome, processor_version=version))
                cases[f"revision outcome under {version}"] = dataclasses.replace(
                    good, outcome=dataclasses.replace(good.outcome, processor_version=version))
                cases[f"revision and header under {version}"] = dataclasses.replace(
                    good, last_revision=with_version(good.last_revision, version),
                    outcome=dataclasses.replace(good.outcome, processor_version=version))
                cases[f"older revision and header under {version}"] = dataclasses.replace(
                    quarantined, last_revision=with_version(quarantined.last_revision, version))
                cases[f"revision field under {version}"] = dataclasses.replace(
                    good, last_revision=dataclasses.replace(good.last_revision, processor_version=version))
            for name, item in cases.items():
                with self.subTest(where, case=name):
                    self.refused(INVALID, arguments(items=others + [item]))
                    self.refused(INVALID, arguments(items=[item] + others))


# ---- R6 ----

class R6ReadingRevisions(Checks):
    def test_revisions_from_the_real_processor_are_read(self) -> None:
        dates = {"steps-minimal": DAY, "steps-maximal": DAY, "steps-zero-and-negative-offsets": DAY,
                 "steps-leap-days": date(2000, 3, 1)}
        # The shared inventory may grow; this test needs only these four vectors.
        self.assertLessEqual(set(dates), set(STEPS_VECTORS))
        for k, (name, day) in enumerate(sorted(dates.items())):
            with self.subTest(vector=name):
                r = vector_rec(name, 71 + k)
                self.assertEqual(sha(projection_bytes(r)), STEPS_VECTORS[name]["sha256"])
                result = self.derived([r], day=day)
                self.assertEqual(standings(result), {71 + k: "contributing"})
                self.assertEqual(total(result), 4321)
                expected_conditions = ("inferred-attribution",) if name == "steps-minimal" else ()
                self.assertEqual(result.header.evidence_conditions, expected_conditions)
                for other in (day - timedelta(days=1), day + timedelta(days=1)):
                    self.assertEqual(self.derived([r], day=other).header.primary_state, "missing")
        # Three vectors share one interval, so none of them contributes.
        together = [vector_rec(name, 81 + k) for k, name in enumerate(sorted(dates)) if dates[name] == DAY]
        result = self.derived(together)
        self.assertEqual(set(standings(result).values()), {"unresolved"})
        self.assertEqual(state_of(result), ("unresolved", ("unallocatable-interval",), None))

    def test_revision_bytes_must_match_their_facts(self) -> None:
        r = rec(1, w("01:30"), w("02:00"), 4321, offset="+05:30")
        item = ev(r)
        revision = item.last_revision
        others = [ev(rec(3, w("10:00"), w("10:30"), 7))]
        self.derived([r, rec(3, w("10:00"), w("10:30"), 7)])

        def header(change):
            return edited(revision, change)

        def at(path, value):
            def change(h):
                target = h
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
            return header(change)

        def without(path):
            def change(h):
                target = h
                for key in path[:-1]:
                    target = target[key]
                del target[path[-1]]
            return header(change)

        cases = {
            "header not JSON": dataclasses.replace(revision, header_bytes=b"not json"),
            "header not UTF-8": dataclasses.replace(revision, header_bytes=b"\xff" + revision.header_bytes),
            "header a JSON array": dataclasses.replace(revision, header_bytes=b"[" + revision.header_bytes + b"]"),
            "record type": at(("record_type",), "heart-rate"),
            "processor version": at(("processor_version",), "interpret-steps@2"),
            "policy identity": at(("policy_identity",), FALLBACK_IDENTITY),
            "body version": at(("body_schema", "body_version"), 2),
            "body version true": at(("body_schema", "body_version"), True),
            "body version as text": at(("body_schema", "body_version"), "1"),
            "body version null": at(("body_schema", "body_version"), None),
            "no body version": without(("body_schema", "body_version")),
            "body record type": at(("body_schema", "record_type"), "weight"),
            "body schema extra key": at(("body_schema", "numeric_fields"), []),
            "record identity": at(("record_id",), "2"),
            "record identity with a leading zero": at(("record_id",), "01"),
            "record identity as a number": at(("record_id",), 1),
            "selection identity": at(("selection_id",), str(revision.selection_id + 1)),
            "source-system kind": at(("source_system_kind",), KIND_B),
            "origin": at(("origin",), ORIGIN_B),
            "body digest": at(("body_sha256",), sha(b'{"count":4322}')),
            "no end": without(("time", "end")),
            "no start": without(("time", "start")),
            "no time": without(("time",)),
            "instant shape": at(("time", "shape"), "instant"),
            "no shape": without(("time", "shape")),
            "shape null": at(("time", "shape"), None),
            "shape in another case": at(("time", "shape"), "Interval"),
            "shape true": at(("time", "shape"), True),
            "end null": at(("time", "end"), None),
            "time an array": at(("time",), []),
            "no start instant": without(("time", "start", "instant")),
            "no end applied offset": without(("time", "end", "applied_offset")),
            "no end local date": without(("time", "end", "local_date")),
            "start local date": at(("time", "start", "local_date"), PREV.isoformat()),
            "end local date": at(("time", "end", "local_date"), NEXT.isoformat()),
            "start applied offset": at(("time", "start", "applied_offset"), "+00:00"),
            "end applied offset": at(("time", "end", "applied_offset"), "-05:30"),
            "start instant": at(("time", "start", "instant"), "not an instant"),
            "end instant a day later": at(("time", "end", "instant"), utc_text(w("02:00", NEXT), "+05:30")),
        }
        bodies = {
            "count zero": b'{"count":0}', "count above the maximum": b'{"count":1000001}',
            "negative count": b'{"count":-4321}', "float count": b'{"count":4321.0}',
            "exponent count": b'{"count":4.321e3}', "text count": b'{"count":"4321"}', "true count": b'{"count":true}',
            "null count": b'{"count":null}', "extra key": b'{"count":4321,"steps":4321}', "no count": b"{}",
            "array body": b"[4321]", "body not JSON": b"count=4321", "body not UTF-8": b'{"count":4321}\xff',
            "other key": b'{"steps":4321}',
        }
        for name, body in bodies.items():
            cases[name] = rebodied(revision, body)
        cases["body without its digest"] = rebodied(revision, b'{"count":4322}', digest=False)
        for name, changed in cases.items():
            with self.subTest(case=name):
                for state in ("revision", "quarantine"):
                    bad = dataclasses.replace(ev(dataclasses.replace(r, state=state)), last_revision=changed)
                    self.refused(INVALID, arguments(items=others + [bad]))
                    self.window_refused(DAY, others + [bad])
        # Re-encoding the real header unchanged is accepted, so each case above fails for its one change.
        self.derived([r], items=[dataclasses.replace(item, last_revision=header(lambda h: None))])

    def test_count_is_read_exactly(self) -> None:
        counts = (1, 2, 999_999, 1_000_000, 4321, 731_415)
        recs = [rec(k + 1, w(f"{8 + k:02d}:00"), w(f"{8 + k:02d}:30"), count) for k, count in enumerate(counts)]
        result = self.derived(recs)
        self.assertEqual(total(result), sum(counts))
        for count in (1, 1_000_000):
            self.assertEqual(total(self.derived([rec(1, w("08:00"), w("08:30"), count)])), count)
        # Fifty records at the maximum add exactly.
        many = [rec(100 + k, w(f"{k // 4:02d}:{k % 4 * 15:02d}"), w(f"{k // 4:02d}:{k % 4 * 15 + 15:02d}"
                                                                    if k % 4 < 3 else f"{k // 4 + 1:02d}:00"),
                    1_000_000) for k in range(50)]
        self.assertEqual(total(self.derived(many)), 50_000_000)
        # The bound is interpret_steps', read when the body is: widened, larger real counts are read exactly.
        with widened_count():
            for count in (1_000_001, 2**31 + 1, 2**53 - 1):
                big = rec(9, w("08:00"), w("08:30"), count)
                self.assertEqual(total(self.derived([big])), count)
        item = ev(rec(1, w("08:00"), w("08:30"), 4321))
        for body in (b'{"count":1000001}', b'{"count":0}', b'{"count":9007199254740991}'):
            with self.subTest(body=body):
                self.refused(INVALID, arguments(items=[dataclasses.replace(
                    item, last_revision=rebodied(item.last_revision, body))]))


# ---- R7 ----

class R7SourceSelection(Checks):
    def test_single_origin_contributes_without_policy(self) -> None:
        recs = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("09:00"), w("09:30"), 7),
                rec(3, w("23:00"), w("00:00", NEXT), 50)]
        result = self.derived(recs)
        self.assertEqual(state_of(result), ("measured", (), 4378))
        self.assertIsNone(result.header.source_selection_policy)
        self.assertEqual(standings(result), {1: "contributing", 2: "contributing", 3: "contributing"})
        other_kind = [rec(1, w("08:00"), w("08:30"), 4321, ORIGIN_B, kind=KIND_B),
                      rec(2, w("09:00"), w("09:30"), 7, ORIGIN_B, kind=KIND_B)]
        self.assertEqual(state_of(self.derived(other_kind)), ("measured", (), 4328))

    def test_several_origins_without_policy_are_unresolved(self) -> None:
        recs = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("09:00"), w("09:30"), 7, ORIGIN_B),
                rec(3, w("10:00"), w("10:30"), 9, ORIGIN_C), rec(4, w("11:00"), w("11:30"), 5)]
        result = self.derived(recs)
        self.assertEqual(state_of(result), ("unresolved", ("selection-unresolved",), None))
        self.assertEqual(set(standings(result).values()), {"unresolved"})
        self.assertEqual(len(standings(result)), 4)
        # The same origin text under two source-system kinds is two origins.
        kinds = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("09:00"), w("09:30"), 7, kind=KIND_B)]
        self.assertEqual(state_of(self.derived(kinds)), ("unresolved", ("selection-unresolved",), None))
        # It is judged per date: a date with one origin keeps its value.
        spread = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("09:00", NEXT), w("09:30", NEXT), 7, ORIGIN_B),
                  rec(3, w("10:00", NEXT), w("10:30", NEXT), 9)]
        self.assertEqual(state_of(self.derived(spread)), ("measured", (), 4321))
        self.assertEqual(state_of(self.derived(spread, day=NEXT)), ("unresolved", ("selection-unresolved",), None))
        # Overlapping or not, no interval adds up; a crossing record also reports unallocatable-interval.
        crossing = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("08:15"), w("08:45"), 7, ORIGIN_B),
                    rec(3, w("23:30", PREV), w("00:30"), 9, ORIGIN_B)]
        result = self.derived(crossing)
        self.assertEqual(state_of(result), ("unresolved", ("selection-unresolved", "unallocatable-interval"), None))
        overlapping = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("08:15"), w("08:45"), 7, ORIGIN_B)]
        self.assertEqual(state_of(self.derived(overlapping)), ("unresolved", ("selection-unresolved",), None))

    def test_policy_excludes_other_origins(self) -> None:
        recs = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("09:00"), w("09:30"), 7),
                rec(3, w("08:15"), w("08:45"), 9, ORIGIN_B), rec(4, w("10:00"), w("10:30"), 5, ORIGIN_B, state="pending"),
                rec(5, w("11:00"), w("11:30"), 6, ORIGIN_B, state="conflict"),
                rec(6, w("12:00"), w("12:30"), 2, ORIGIN_C, state="failed"),
                rec(7, w("23:00", PREV), w("01:00"), 3, ORIGIN_C),
                rec(8, w("13:00"), w("13:30"), 8, ORIGIN_A, kind=KIND_B),
                rec(9, w("14:00"), w("14:30"), 1, ORIGIN_C, state="quarantine")]
        for first, last in ((None, None), (DAY, DAY), (PREV, None), (None, NEXT)):
            with self.subTest(first=first, last=last):
                result = self.derived(recs, [policy(70, (ORIGIN_A,), first, last)])
                self.assertEqual(standings(result), {1: "contributing", 2: "contributing"})
                self.assertEqual(state_of(result), ("measured", (), 4328))
                self.assertEqual(result.header.source_selection_policy, 70)
        result = self.derived(recs, [policy(71, (ORIGIN_C,))])
        self.assertEqual(standings(result), {6: "failed", 7: "unresolved", 9: "quarantined"})
        self.assertEqual(state_of(result), ("failed", ("unallocatable-interval",), None))
        result = self.derived(recs, [policy(72, (ORIGIN_A,), kind=KIND_B)])
        self.assertEqual((standings(result), total(result)), ({8: "contributing"}, 8))

    def test_policy_combination_sums_disjoint_intervals(self) -> None:
        recs = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("08:30"), w("09:00"), 7, ORIGIN_B),
                rec(3, w("09:00"), w("09:15"), 9, ORIGIN_C), rec(4, w("10:00"), w("10:30"), 5, ORIGIN_B)]
        both = [policy(70, (ORIGIN_A, ORIGIN_B, ORIGIN_C))]
        result = self.derived(recs, both)
        self.assertEqual(state_of(result), ("measured", (), 4342))
        # Overlaps between the combined origins are unresolved; the rest still add up.
        overlapping = recs + [rec(5, w("10:15"), w("10:45"), 11, ORIGIN_A)]
        result = self.derived(overlapping, both)
        self.assertEqual(state_of(result), ("partial", ("unallocatable-interval",), 4337))
        self.assertEqual(standings(result)[4], "unresolved")
        self.assertEqual(standings(result)[5], "unresolved")
        # A combination that leaves one origin out excludes it.
        result = self.derived(overlapping, [policy(71, (ORIGIN_A, ORIGIN_C))])
        self.assertEqual(state_of(result), ("measured", (), 4341))

    def test_origin_count_ignores_records_without_a_usable_revision(self) -> None:
        a = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("09:00"), w("09:30"), 7)]
        for state in ("quarantine", "failed", "failed-after-revision", "failed-after-quarantine", "policy-pending",
                      "unmodeled", "conflict"):
            with self.subTest(state=state):
                b = rec(3, w("10:00"), w("10:30"), 9, ORIGIN_B, state=state)
                result = self.derived(a + [b])
                self.assertEqual(total(result), 4328)
                self.assertEqual(result.header.primary_state, "partial")
                self.assertNotIn("selection-unresolved", result.header.evidence_conditions)
                self.assertEqual((standings(result)[1], standings(result)[2]), ("contributing", "contributing"))
        all_kinds = a + [rec(10 + k, w(f"{10 + k:02d}:00"), w(f"{10 + k:02d}:30"), 9, origin, state=state)
                         for k, (origin, state) in enumerate(((ORIGIN_B, "quarantine"), (ORIGIN_C, "failed"),
                                                              (ORIGIN_D, "policy-pending"), (ORIGIN_B, "unmodeled"),
                                                              (ORIGIN_C, "conflict")))]
        self.assertEqual(total(self.derived(all_kinds)), 4328)

    def test_policy_identity_is_in_the_header(self) -> None:
        recs = [rec(1, w("08:00"), w("08:30"), 4321)]
        for policy_id in (1, 70, 2**53 + 1, 2**70, 10**40 + 7):
            with self.subTest(policy_id=policy_id):
                result = self.derived(recs, [policy(policy_id, (ORIGIN_A,))])
                self.assertEqual(json.loads(result.header_bytes)["source_selection_policy"], str(policy_id))
                self.assertEqual(result.header.source_selection_policy, policy_id)
        self.assertIsNone(json.loads(self.derived(recs).header_bytes)["source_selection_policy"])
        result = self.derived(recs, [policy(70, (ORIGIN_A,), NEXT, None)])
        self.assertIsNone(result.header.source_selection_policy)
        result = self.derived([], [policy(71, (ORIGIN_B,), DAY, DAY)])
        self.assertEqual((result.header.source_selection_policy, result.header.primary_state), (71, "missing"))


# ---- R8 ----

class R8Placement(Checks):
    def test_record_is_placed_by_its_local_dates(self) -> None:
        cases = (
            (rec(1, w("01:30", NEXT), w("02:00", NEXT), 4321, offset="+05:30"), NEXT),
            (rec(1, w("19:00"), w("19:30"), 4321, offset="-08:00"), DAY),
            (rec(1, w("23:30"), w("23:59"), 4321, offset="+14:00"), DAY),
            (rec(1, w("00:10"), w("00:40"), 4321, offset="-12:00"), DAY),
            (rec(1, w("12:00", PREV), w("12:30", PREV), 4321, offset="+05:45"), PREV),
        )
        for r, day in cases:
            with self.subTest(start=r.start, offset=r.start_offset):
                for other in (PREV, DAY, NEXT):
                    result = self.derived([r], day=other)
                    self.assertEqual(standings(result), {1: "contributing"} if other == day else {})
        # The UTC date is not the local date.
        r = rec(1, w("01:30"), w("02:00"), 4321, offset="+05:30")
        self.assertTrue(r.start.startswith(PREV.isoformat()))
        self.assertEqual(total(self.derived([r])), 4321)
        self.assertEqual(standings(self.derived([r], day=PREV)), {})

    def test_interval_ending_at_local_midnight_stays_on_its_day(self) -> None:
        for offset in ("+00:00", "+05:30", "-08:00", "+14:00", "-12:00"):
            for end in ("00:00", "00:00:00", "00:00:00.000", "00:00:00.000000", "00:00:00.000000000"):
                with self.subTest(offset=offset, end=end):
                    bucket = rec(1, w("23:00"), w(end, NEXT), 4321, offset=offset)
                    result = self.derived([bucket])
                    self.assertEqual(state_of(result), ("measured", (), 4321))
                    self.assertEqual(standings(self.derived([bucket], day=NEXT)), {})
        # One nanosecond later it is on two dates.
        late = rec(1, w("23:00"), w("00:00:00.000000001", NEXT), 4321)
        self.assertEqual(state_of(self.derived([late])), ("unresolved", ("unallocatable-interval",), None))
        self.assertEqual(standings(self.derived([late], day=NEXT)), {1: "unresolved"})
        # A whole day from midnight to midnight is on one date, and two days on two.
        self.assertEqual(total(self.derived([rec(1, w("00:00"), w("00:00", NEXT), 4321)])), 4321)
        two = rec(1, w("00:00"), w("00:00", NEXT + timedelta(days=1)), 4321)
        for day, expected in ((DAY, {1: "unresolved"}), (NEXT, {1: "unresolved"}), (NEXT + timedelta(days=1), {})):
            self.assertEqual(standings(self.derived([two], day=day)), expected)
        # A start at midnight is on its own date, and a 00:00 end of a whole-day bucket touches the next one.
        buckets = [rec(1, w("00:00"), w("01:00"), 10), rec(2, w("23:00"), w("00:00", NEXT), 20),
                   rec(3, w("00:00", NEXT), w("01:00", NEXT), 30)]
        self.assertEqual(state_of(self.derived(buckets)), ("measured", (), 30))
        self.assertEqual(state_of(self.derived(buckets, day=NEXT)), ("measured", (), 30))
        # The zero-and-negative-offsets vector ends at local midnight on its start's own date.
        self.assertEqual(total(self.derived([vector_rec("steps-zero-and-negative-offsets", 5)])), 4321)

    def test_midnight_uses_the_end_offset(self) -> None:
        # Midnight under the end's offset only: one date.
        end_midnight = Rec(1, utc_text(w("22:00"), "+01:00"), utc_text(w("00:00", NEXT), "+02:00"), 4321, ORIGIN_A,
                           "+01:00", "+02:00")
        self.assertEqual(state_of(self.derived([end_midnight])), ("measured", (), 4321))
        self.assertEqual(standings(self.derived([end_midnight], day=NEXT)), {})
        # Midnight under the start's offset only: two dates.
        start_midnight = Rec(1, utc_text(w("22:00"), "+01:00"), utc_text(w("00:00", NEXT), "+01:00"), 4321,
                             ORIGIN_A, "+01:00", "+02:00")
        self.assertEqual(state_of(self.derived([start_midnight])), ("unresolved", ("unallocatable-interval",), None))
        self.assertEqual(standings(self.derived([start_midnight], day=NEXT)), {1: "unresolved"})
        # Midnight in UTC is not local midnight.
        utc_midnight = Rec(1, utc_text(w("23:00"), "+05:30"), utc_text(w("00:00", NEXT), "+00:00"), 4321, ORIGIN_A,
                           "+05:30", "+05:30")
        self.assertEqual(state_of(self.derived([utc_midnight])), ("unresolved", ("unallocatable-interval",), None))
        local_midnight = rec(1, w("20:00"), w("00:00", NEXT), 4321, offset="+05:30")
        self.assertEqual(state_of(self.derived([local_midnight])), ("measured", (), 4321))
        # An offset change that puts the end's date before the start's spans the dates between them.
        backwards = Rec(1, utc_text(w("00:30", NEXT), "+14:00"), utc_text(w("23:00", PREV), "-12:00"), 4321,
                        ORIGIN_A, "+14:00", "-12:00")
        self.assertLess(epoch_ns(backwards.start), epoch_ns(backwards.end))
        for day, expected in ((PREV, {1: "unresolved"}), (DAY, {1: "unresolved"}), (NEXT, {1: "unresolved"}),
                              (PREV - timedelta(days=1), {}), (NEXT + timedelta(days=1), {})):
            with self.subTest(day=day.isoformat()):
                self.assertEqual(standings(self.derived([backwards], day=day)), expected)
        # An end at local midnight on the start's own date, after a backward offset change, is on that one date.
        same_day = Rec(1, utc_text(w("00:30"), "+05:00"), utc_text(w("00:00"), "+00:00"), 4321, ORIGIN_A,
                       "+05:00", "+00:00")
        self.assertEqual(state_of(self.derived([same_day])), ("measured", (), 4321))

    def test_inferred_attribution_is_reported(self) -> None:
        inferred = rec(1, w("02:00"), w("02:30"), 4321, zone="Asia/Kolkata")
        experienced = rec(2, w("12:00"), w("12:30"), 7)
        result = self.derived([inferred, experienced])
        self.assertEqual(state_of(result), ("measured", ("inferred-attribution",), 4328))
        identity = steps_revision(inferred).policy_identity
        self.assertTrue(identity.startswith("fallback-timezone:"))
        self.assertEqual(result.header.fallback_timezone_identities, (identity,))
        self.assertEqual(json.loads(result.evidence_bytes)["evidence"][0]["policy_identity"], identity)
        # An inferred record that does not contribute is listed, but reports no inferred attribution.
        overlapping = [inferred, rec(3, w("02:10"), w("02:20"), 9)]
        result = self.derived(overlapping)
        self.assertEqual(state_of(result), ("unresolved", ("unallocatable-interval",), None))
        self.assertEqual(result.header.fallback_timezone_identities, (identity,))
        self.assertEqual(state_of(self.derived([experienced])), ("measured", (), 7))
        chatham = rec(4, w("05:00"), w("05:30"), 5, zone="Pacific/Chatham")
        result = self.derived([chatham])
        self.assertEqual(state_of(result), ("measured", ("inferred-attribution",), 5))


# ---- R9 ----

class R9CrossingIntervals(Checks):
    def test_day_crossing_interval_is_unresolved_on_every_date(self) -> None:
        crossing = rec(1, w("22:00", PREV), w("02:00", NEXT), 4321)
        for day in (PREV, DAY, NEXT):
            with self.subTest(day=day.isoformat()):
                result = self.derived([crossing], day=day)
                self.assertEqual(standings(result), {1: "unresolved"})
                self.assertEqual(state_of(result), ("unresolved", ("unallocatable-interval",), None))
        for day in (PREV - timedelta(days=1), NEXT + timedelta(days=1)):
            self.assertEqual(self.derived([crossing], day=day).header.primary_state, "missing")
        short = rec(2, w("23:50"), w("00:10", NEXT), 4321, offset="+05:30")
        for day in (DAY, NEXT):
            self.assertEqual(state_of(self.derived([short], day=day)), ("unresolved", ("unallocatable-interval",), None))

    def test_day_crossing_interval_is_never_split(self) -> None:
        crossing = rec(1, w("23:50"), w("00:10", NEXT), MARKER_COUNT)
        recs = [crossing, rec(2, w("08:00"), w("08:30"), 100), rec(3, w("08:00", NEXT), w("08:30", NEXT), 200),
                rec(4, w("23:00"), w("23:50"), 300), rec(5, w("00:10", NEXT), w("01:00", NEXT), 400)]
        today, tomorrow = self.derived(recs), self.derived(recs, day=NEXT)
        self.assertEqual(state_of(today), ("partial", ("unallocatable-interval",), 400))
        self.assertEqual(state_of(tomorrow), ("partial", ("unallocatable-interval",), 600))
        self.assertEqual(standings(today)[1], "unresolved")
        self.assertEqual(standings(tomorrow)[1], "unresolved")
        self.assertEqual(total(today) + total(tomorrow), 1000)

    def test_crossing_interval_does_not_block_overlapping_contributors(self) -> None:
        crossing = rec(1, w("23:00", PREV), w("01:00"), 4321)
        inside = [rec(2, w("00:10"), w("00:20"), 7), rec(3, w("00:20"), w("00:40"), 9)]
        result = self.derived([crossing] + inside)
        self.assertEqual(state_of(result), ("partial", ("unallocatable-interval",), 16))
        self.assertEqual(standings(result), {1: "unresolved", 2: "contributing", 3: "contributing"})
        # Two crossings that overlap each other leave the date's single-day records alone.
        other = rec(4, w("23:30", PREV), w("00:30"), 5)
        result = self.derived([crossing, other] + inside, day=DAY)
        self.assertEqual(total(result), 16)
        # A crossing record still counts as an origin.
        b = rec(5, w("23:30", PREV), w("00:05"), 3, ORIGIN_B)
        result = self.derived([b] + inside)
        self.assertEqual(state_of(result), ("unresolved", ("selection-unresolved", "unallocatable-interval"), None))
        result = self.derived([b] + inside, [policy(70, (ORIGIN_A, ORIGIN_B))])
        self.assertEqual(state_of(result), ("partial", ("unallocatable-interval",), 16))


# ---- R10 ----

class R10OverlappingIntervals(Checks):
    def test_overlapping_intervals_are_unresolved(self) -> None:
        cases = {
            "partial": ([("08:00", "08:30"), ("08:15", "08:45")], {1, 2}),
            "containment": ([("08:00", "09:00"), ("08:10", "08:20")], {1, 2}),
            "same start": ([("08:00", "08:30"), ("08:00", "08:10")], {1, 2}),
            "same end": ([("08:00", "08:30"), ("08:20", "08:30")], {1, 2}),
            "one nanosecond": ([("08:00", "08:30:00.000000001"), ("08:30", "09:00")], {1, 2}),
            "disjoint third": ([("08:00", "08:30"), ("08:15", "08:45"), ("09:00", "09:30")], {1, 2}),
        }
        for name, (spans, overlapping) in cases.items():
            with self.subTest(name):
                recs = [rec(k + 1, w(start), w(end), 10 * (k + 1)) for k, (start, end) in enumerate(spans)]
                result = self.derived(recs)
                self.assertEqual({rid for rid, standing in standings(result).items() if standing == "unresolved"},
                                 overlapping)
                self.assertIn("unallocatable-interval", result.header.evidence_conditions)
        # Across origins under a combination, and across offsets.
        mixed = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("13:45"), w("14:15"), 7, ORIGIN_B, "+05:30")]
        self.assertEqual(state_of(self.derived(mixed, [policy(70, (ORIGIN_A, ORIGIN_B))])),
                         ("unresolved", ("unallocatable-interval",), None))

    def test_touching_intervals_do_not_overlap(self) -> None:
        for left_end, right_start in (("08:30", "08:30"), ("08:30:00.000", "08:30:00.000000000"),
                                      ("08:30:00.000000", "08:30"), ("08:30:00.000000001", "08:30:00.000000001"),
                                      ("08:30:00.123", "08:30:00.123000000")):
            with self.subTest(left_end=left_end, right_start=right_start):
                recs = [rec(1, w("08:00"), w(left_end), 4321), rec(2, w(right_start), w("09:00"), 7)]
                self.assertEqual(state_of(self.derived(recs)), ("measured", (), 4328))
        # Touching across offsets, and a chain of touching quarter hours.
        across = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("14:00"), w("14:30"), 7, offset="+05:30")]
        self.assertEqual(state_of(self.derived(across)), ("measured", (), 4328))
        chain = [rec(k + 1, w(f"{k // 4:02d}:{k % 4 * 15:02d}"),
                     w(f"{(k + 1) // 4:02d}:{(k + 1) % 4 * 15:02d}") if k < 95 else w("00:00", NEXT), k + 1)
                 for k in range(96)]
        self.assertEqual(state_of(self.derived(chain)), ("measured", (), sum(range(1, 97))))
        # One nanosecond of overlap is an overlap.
        recs = [rec(1, w("08:00"), w("08:30:00.000000002"), 4321), rec(2, w("08:30:00.000000001"), w("09:00"), 7)]
        self.assertEqual(state_of(self.derived(recs)), ("unresolved", ("unallocatable-interval",), None))

    def test_identical_intervals_are_not_counted_once(self) -> None:
        for copies in (2, 3):
            with self.subTest(copies=copies):
                recs = [rec(k + 1, w("08:00"), w("08:30"), 4321) for k in range(copies)]
                result = self.derived(recs)
                self.assertEqual(state_of(result), ("unresolved", ("unallocatable-interval",), None))
                self.assertEqual(set(standings(result).values()), {"unresolved"})
        recs = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("08:00"), w("08:30"), 4321),
                rec(3, w("09:00"), w("09:30"), 7)]
        self.assertEqual(state_of(self.derived(recs)), ("partial", ("unallocatable-interval",), 7))
        # Identical intervals from two combined origins too.
        recs = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("08:00"), w("08:30"), 4321, ORIGIN_B)]
        self.assertEqual(state_of(self.derived(recs, [policy(70, (ORIGIN_A, ORIGIN_B))])),
                         ("unresolved", ("unallocatable-interval",), None))

    def test_every_record_in_an_overlap_chain_is_unresolved(self) -> None:
        recs = [rec(1, w("08:00"), w("08:20"), 1), rec(2, w("08:15"), w("08:40"), 2), rec(3, w("08:35"), w("09:00"), 4),
                rec(4, w("09:00"), w("09:30"), 8)]
        result = self.derived(recs)
        self.assertEqual(standings(result), {1: "unresolved", 2: "unresolved", 3: "unresolved", 4: "contributing"})
        self.assertEqual(total(result), 8)
        # A long chain, and one long interval that meets many short disjoint ones.
        chain = [rec(k + 1, w(f"{10 + k // 6:02d}:{k % 6 * 10:02d}"),
                     w(f"{10 + (k * 10 + 15) // 60:02d}:{(k * 10 + 15) % 60:02d}"), k + 1) for k in range(50)]
        result = self.derived(chain + [rec(99, w("20:00"), w("20:30"), 1000)])
        self.assertEqual(total(result), 1000)
        self.assertEqual(sum(1 for standing in standings(result).values() if standing == "unresolved"), 50)
        long = [rec(1, w("06:00"), w("12:00"), 1)] + [rec(k + 2, w(f"{6 + k:02d}:10"), w(f"{6 + k:02d}:20"), 10)
                                                      for k in range(6)]
        result = self.derived(long + [rec(50, w("12:00"), w("12:10"), 3)])
        self.assertEqual(total(result), 3)
        self.assertEqual(sum(1 for standing in standings(result).values() if standing == "unresolved"), 7)


# ---- R11 ----

class R11Standings(Checks):
    def entry_of(self, result, record_id: int) -> dict:
        return next(item for item in json.loads(result.evidence_bytes)["evidence"]
                    if item["record_id"] == str(record_id))

    def test_source_conflict_is_in_conflict(self) -> None:
        conflict = rec(1, w("08:00"), w("08:30"), 4321, state="conflict")
        result = self.derived([conflict])
        self.assertEqual(self.entry_of(result, 1), {"record_id": "1", "selection_id": "15", "outcome_id": None,
                                                    "standing": "in-conflict", "processor_version": None,
                                                    "policy_identity": None})
        self.assertEqual(state_of(result), ("unresolved", ("source-conflict",), None))
        with_value = self.derived([conflict, rec(2, w("09:00"), w("09:30"), 7)])
        self.assertEqual(state_of(with_value), ("partial", ("source-conflict",), 7))
        # A conflict from another origin does not count as an origin, and does not block an overlap.
        other = self.derived([rec(1, w("08:00"), w("08:30"), 4321, ORIGIN_B, state="conflict"),
                              rec(2, w("08:00"), w("08:30"), 7)])
        self.assertEqual(state_of(other), ("partial", ("source-conflict",), 7))

    def test_failed_job_is_failed_even_with_an_older_outcome(self) -> None:
        for state, selection in (("failed", "15"), ("failed-after-revision", "11"), ("failed-after-quarantine", "15")):
            with self.subTest(state=state):
                result = self.derived([rec(1, w("08:00"), w("08:30"), 4321, state=state)])
                self.assertEqual(self.entry_of(result, 1), {"record_id": "1", "selection_id": selection,
                                                            "outcome_id": None, "standing": "failed",
                                                            "processor_version": PV, "policy_identity": None})
                self.assertEqual(state_of(result), ("failed", (), None))
                mixed = self.derived([rec(1, w("08:00"), w("08:30"), 4321, state=state),
                                      rec(2, w("08:00"), w("08:30"), 7), rec(3, w("12:00"), w("12:30"), 9,
                                                                             state="quarantine")])
                self.assertEqual(state_of(mixed), ("partial", (), 7))
        # Failed outranks every other no-value state.
        result = self.derived([rec(1, w("08:00"), w("08:30"), 1, state="failed"),
                               rec(2, w("09:00"), w("09:30"), 1, state="quarantine"),
                               rec(3, w("10:00"), w("10:30"), 1, state="policy-pending"),
                               rec(4, w("11:00"), w("11:30"), 1, state="conflict")])
        self.assertEqual(result.header.primary_state, "failed")

    def test_policy_pending_and_quarantine_keep_their_outcome(self) -> None:
        for state, standing, primary in (("quarantine", "quarantined", "quarantined"),
                                         ("policy-pending", "policy-pending", "policy-pending")):
            for identity in ("none", FALLBACK_IDENTITY):
                with self.subTest(state=state, identity=identity):
                    r = rec(1, w("08:00"), w("08:30"), 4321, state=state, outcome_policy=identity)
                    result = self.derived([r])
                    self.assertEqual(self.entry_of(result, 1), {"record_id": "1", "selection_id": "15",
                                                                "outcome_id": "16", "standing": standing,
                                                                "processor_version": PV,
                                                                "policy_identity": identity})
                    self.assertEqual(state_of(result), (primary, (), None))
                    self.assertEqual(result.header.fallback_timezone_identities,
                                     () if identity == "none" else (identity,))
        result = self.derived([rec(1, w("08:00"), w("08:30"), 1, state="policy-pending"),
                               rec(2, w("09:00"), w("09:30"), 1, state="quarantine")])
        self.assertEqual(result.header.primary_state, "quarantined")
        result = self.derived([rec(1, w("08:00"), w("08:30"), 1, state="policy-pending"),
                               rec(2, w("09:00"), w("09:30"), 1, state="unmodeled")])
        self.assertEqual(result.header.primary_state, "policy-pending")

    def test_unmodeled_outcome_is_unresolved(self) -> None:
        r = rec(1, w("08:00"), w("08:30"), 4321, state="unmodeled")
        result = self.derived([r])
        self.assertEqual(self.entry_of(result, 1), {"record_id": "1", "selection_id": "15", "outcome_id": "16",
                                                    "standing": "unresolved", "processor_version": PV,
                                                    "policy_identity": "none"})
        # Unresolved for want of a processor, not by selection, crossing, or overlap: no condition is reported.
        self.assertEqual(state_of(result), ("unresolved", (), None))
        result = self.derived([r, rec(2, w("08:00"), w("08:30"), 7), rec(3, w("09:00"), w("09:30"), 9, ORIGIN_B,
                                                                          state="unmodeled")])
        self.assertEqual(state_of(result), ("partial", (), 7))

    def test_unsettled_record_is_evidence_pending(self) -> None:
        pending = rec(1, w("08:00"), w("08:30"), 4321, state="pending")
        others = [rec(2, w("09:00"), w("09:30"), 7), rec(3, w("10:00"), w("10:30"), 9, state="quarantine")]
        self.refused(PENDING, arguments([pending]))
        self.refused(PENDING, arguments(others + [pending]))
        self.refused(PENDING, arguments([pending] + others, [policy(70, (ORIGIN_A,))]))
        crossing = rec(4, w("23:00", PREV), w("01:00"), 4321, state="pending")
        self.refused(PENDING, arguments(others + [crossing]))
        self.refused(PENDING, arguments(others + [crossing], day=PREV))
        # Ignored when the policy excludes it or it is not on the date.
        self.derived(others + [rec(5, w("08:00"), w("08:30"), 1, ORIGIN_B, state="pending")], [policy(70, (ORIGIN_A,))])
        self.derived(others + [rec(5, w("08:00", NEXT), w("08:30", NEXT), 1, state="pending")])
        self.derived(others + [rec(5, w("23:00"), w("00:00", NEXT), 1, state="pending")], day=NEXT)
        # A caller fault is refused as such, even with a pending record.
        self.refused(INVALID, arguments([pending], positions=()))
        self.refused(INVALID, arguments(items=[ev(pending), ev(others[0]), ev(others[0])]))
        self.refused(INVALID, arguments([pending], [policy(70, (ORIGIN_A,)), policy(71, (ORIGIN_B,))]))

    def test_records_without_revision_are_placed_by_last_revision(self) -> None:
        for state in ("quarantine", "policy-pending", "unmodeled", "failed", "failed-after-quarantine", "conflict"):
            with self.subTest(state=state):
                r = rec(1, w("23:30", PREV), w("00:30"), 4321, state=state)
                for day in (PREV, DAY):
                    self.assertEqual(set(standings(self.derived([r], day=day))), {1})
                self.assertEqual(standings(self.derived([r], day=NEXT)), {})
                # Its last revision's dates may cross; it is still not unresolved by R9.
                result = self.derived([r])
                self.assertNotIn("unallocatable-interval", result.header.evidence_conditions)
                midnight = rec(2, w("23:00"), w("00:00", NEXT), 4321, state=state)
                self.assertEqual(standings(self.derived([midnight], day=NEXT)), {})


# ---- R12 ----

class R12StateAndValue(Checks):
    def test_value_exists_exactly_with_a_contributor(self) -> None:
        self.assertEqual(state_of(self.derived([rec(1, w("08:00"), w("08:30"), 1)])), ("measured", (), 1))
        no_value = [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("08:15"), w("08:45"), 7),
                    rec(3, w("23:00", PREV), w("01:00"), 9), rec(4, w("10:00"), w("10:30"), 5, state="unmodeled")]
        result = self.derived(no_value)
        self.assertEqual((result.body_bytes, result.header.body_sha256, result.header.coverage.contributing),
                         (None, None, 0))
        self.assertEqual(result.header.primary_state, "unresolved")
        result = self.derived(no_value + [rec(5, w("11:00"), w("11:30"), 1)])
        self.assertEqual(state_of(result), ("partial", ("unallocatable-interval",), 1))
        # No Steps records is missing, never a measured zero.
        result = self.derived([])
        self.assertEqual(state_of(result), ("missing", (), None))

    def test_states_and_conditions_follow_the_rules(self) -> None:
        days = []
        for seed in range(70):
            recs, policies = generated_day(seed, random.Random(seed).choice((1, 3, 8, 20, 40, 90)), pending=seed % 7 == 0)
            days += [(seed, day, recs, policies, model(day, recs, policies)) for day in (PREV, DAY, NEXT)]
        # The model finds every state and condition this unit can give somewhere in the generated days.
        headers = [json.loads(expected[1]) for *_, expected in days if expected[0] == "summary"]
        self.assertEqual({header["primary_state"] for header in headers},
                         {"measured", "partial", "missing", "failed", "quarantined", "policy-pending", "unresolved"})
        self.assertEqual({name for header in headers for name in header["evidence_conditions"]},
                         {"selection-unresolved", "unallocatable-interval", "source-conflict", "inferred-attribution"})
        self.assertIn(("failure", PENDING), [expected for *_, expected in days])
        for seed, day, recs, policies, _ in days:
            with self.subTest(seed=seed, day=day.isoformat()):
                result = self.outcome(recs, policies, day)
                if result is not None:
                    self.assertEqual(result.body_bytes is not None, result.header.coverage.contributing > 0)

    def test_summary_decodes_to_an_equal_summary(self) -> None:
        days = [generated_day(200 + seed, 40) for seed in range(6)]
        days.append(([rec(1, w("08:00"), w("08:30"), 4321, zone="Asia/Kolkata"),
                      rec(2, w("09:00"), w("09:30"), 7, state="conflict")], [policy(2**70, (ORIGIN_A,))]))
        for number, (recs, policies) in enumerate(days):
            with self.subTest(day=number):
                result = self.outcome(recs, policies)
                if result is None:
                    continue
                decoded = summary_contract.decode_summary(result.header_bytes, result.evidence_bytes,
                                                          result.body_bytes)
                self.assertEqual(decoded, result)
                self.assertEqual(decoded.summary_sha256, result.summary_sha256)


# ---- R13 ----

class R13Body(Checks):
    def test_body_is_the_exact_sum(self) -> None:
        rng = random.Random(13)
        counts = [rng.randrange(1, 1_000_001) for _ in range(300)]
        recs = [rec(k + 1, w(f"{k // 15:02d}:{k % 15 * 4:02d}"), w(f"{k // 15:02d}:{k % 15 * 4 + 3:02d}"), count)
                for k, count in enumerate(counts)]
        result = self.derived(recs)
        self.assertEqual(total(result), sum(counts))
        self.assertEqual(result.body_bytes, b'{"steps":' + str(sum(counts)).encode() + b"}")
        self.assertEqual(result.header.body_sha256, sha(result.body_bytes))
        # Only contributors add: unresolved, failed, and excluded counts never do.
        mixed = recs[:3] + [rec(400, w("23:00", PREV), w("00:30"), 999_999), rec(401, w("20:00"), w("21:00"), 999_998,
                                                                                    state="failed"),
                            rec(402, w("21:00"), w("21:30"), 999_997, ORIGIN_B)]
        self.assertEqual(total(self.derived(mixed, [policy(70, (ORIGIN_A,))])), sum(counts[:3]))

    def test_body_is_canonical_and_absent_without_value(self) -> None:
        for count in (1, 9, 10, 4321, 1_000_000):
            result = self.derived([rec(1, w("08:00"), w("08:30"), count)])
            self.assertEqual(result.body_bytes, canonical_bytes({"steps": count}))
            self.assertEqual(result.body_bytes, b'{"steps":%d}' % count)
            self.assertEqual(json.loads(result.body_bytes), {"steps": count})
            self.assertIs(type(json.loads(result.body_bytes)["steps"]), int)
        for recs in ([], [rec(1, w("08:00"), w("08:30"), 4321, state="quarantine")],
                     [rec(1, w("23:00", PREV), w("00:30"), 4321)],
                     [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("09:00"), w("09:30"), 7, ORIGIN_B)]):
            with self.subTest(records=len(recs)):
                result = self.derived(recs)
                self.assertIsNone(result.body_bytes)
                self.assertIsNone(result.header.body_sha256)
                self.assertIsNone(json.loads(result.header_bytes)["body_sha256"])

    def test_total_beyond_safe_integer_is_refused(self) -> None:
        with widened_count():
            half = 2**52
            cases = {
                "exactly the limit": ([half, half - 1], None),
                "one above the limit": ([half, half], OUT_OF_RANGE),
                "two above the limit": ([half, half + 1], OUT_OF_RANGE),
                "three at the limit": ([SAFE, SAFE, SAFE], OUT_OF_RANGE),
                "the limit and one": ([SAFE, 1], OUT_OF_RANGE),
                "the limit alone": ([SAFE], None),
            }
            for name, (counts, failure) in cases.items():
                with self.subTest(name):
                    recs = [rec(k + 1, w(f"{8 + k:02d}:00"), w(f"{8 + k:02d}:30"), count)
                            for k, count in enumerate(counts)]
                    if failure is None:
                        self.assertEqual(total(self.derived(recs)), sum(counts))
                    else:
                        self.refused(failure, arguments(recs))
            # Counts that do not contribute never reach the limit.
            unresolved = [rec(1, w("08:00"), w("08:30"), SAFE), rec(2, w("08:10"), w("08:20"), SAFE),
                          rec(3, w("09:00"), w("09:30"), 5)]
            self.assertEqual(total(self.derived(unresolved)), 5)


# ---- R14 ----

class R14WatermarkAndUpstream(Checks):
    def test_positions_reach_the_header_unchanged(self) -> None:
        recs = [rec(1, w("08:00"), w("08:30"), 4321)]
        far = timezone(timedelta(hours=-11, minutes=-30))
        sets = (
            POSITIONS,
            POSITIONS[:1],
            (summary_contract.DeliveryPosition("installation-é", 2**70, datetime(2026, 1, 15, 23, 59, 59, 999_999, tzinfo=far),
                                               datetime(2026, 1, 15, 23, 59, 59, 999_999, tzinfo=far)),),
            tuple(summary_contract.DeliveryPosition(f"installation-{k:02d}", k + 1,
                                                    datetime(2026, 1, 15, 22, k, tzinfo=UTC),
                                                    datetime(2026, 1, 15, 22, k, 30, tzinfo=UTC).astimezone(IST))
                  for k in (7, 3, 11, 0, 5)),
        )
        for positions in sets:
            with self.subTest(positions=len(positions)):
                result = self.derived(recs, positions=positions)
                expected = summary_contract.build_summary(
                    measure="daily-steps", record_type="steps", local_date=DAY, derivation_version=V1,
                    processor_version=PV, source_selection_policy=None,
                    evidence=(summary_contract.EvidenceEntry(1, 11, 12, "contributing", PV, "none"),),
                    reported_conditions=(), positions=positions, body=b'{"steps":4321}')
                self.assertEqual(result.header.watermark, expected.header.watermark)
                for given in (iter(positions), tuple(positions), frozenset(positions), (p for p in positions)):
                    self.assertEqual(derive_daily_steps(local_date=DAY, processor_version=PV,
                                                        evidence=[ev(r) for r in recs], policies=(),
                                                        positions=given), result)

    def test_refused_positions_are_input_invalid(self) -> None:
        good = POSITIONS[1]
        naive = datetime(2026, 1, 15, 22)
        refused = {
            "none": (),
            "not a position": (good, dataclasses.astuple(good)),
            "repeated installation": (good, dataclasses.replace(good, sequence=42)),
            "empty installation": (dataclasses.replace(good, installation_id=""),),
            "sequence zero": (dataclasses.replace(good, sequence=0),),
            "sequence as text": (dataclasses.replace(good, sequence="41"),),
            "sequence true": (dataclasses.replace(good, sequence=True),),
            "naive receipt time": (dataclasses.replace(good, receipt_time=naive),),
            "naive processing time": (dataclasses.replace(good, processed_at=naive),),
            "processed before receipt": (dataclasses.replace(good, processed_at=good.receipt_time - timedelta(
                microseconds=1)),),
            "date instead of time": (dataclasses.replace(good, receipt_time=DAY),),
        }
        days = {
            "a day with a value": [rec(1, w("08:00"), w("08:30"), 4321)],
            "a missing day": [],
            "an unresolved day": [rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("09:00"), w("09:30"), 7, ORIGIN_B)],
            "a pending day": [rec(1, w("08:00"), w("08:30"), 4321, state="pending")],
        }
        for name, positions in refused.items():
            for day_name, recs in days.items():
                with self.subTest(name, day=day_name):
                    self.refused(INVALID, arguments(recs, positions=positions))
        for bare in (None, good, "installation-a", {good: 1}, 5):
            with self.subTest(bare=type(bare).__name__):
                self.refused(INVALID, arguments(days["a day with a value"]) | {"positions": bare})

    def test_upstream_defect_is_invariant_violated(self) -> None:
        days = {
            "measured": ([rec(1, w("08:00"), w("08:30"), 4321)], ()),
            "partial": ([rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("09:00"), w("09:30"), 7, state="failed")], ()),
            "unresolved": ([rec(1, w("08:00"), w("08:30"), 4321), rec(2, w("09:00"), w("09:30"), 7, ORIGIN_B)], ()),
            "with a policy": ([rec(1, w("08:00"), w("08:30"), 4321)], (policy(70, (ORIGIN_A,)),)),
        }
        for name, (recs, policies) in days.items():
            for refusal in ("summary-state-inconsistent", "summary-input-invalid", "summary-bytes-invalid"):
                with self.subTest(name, refusal=refusal):
                    failure, calls, seen = refused_upstream(arguments(recs, policies), refusal)
                    self.assertGreaterEqual(calls, 1, "the unit calls summary_contract.build_summary")
                    self.assertEqual(seen, calls, "the refused call is the last one the unit makes")
                    self.assertIsNotNone(failure)
                    self.assertIs(type(failure), DailyStepsFailure)
                    self.assertEqual(failure.args, (INVARIANT,))
                    self.assertIsNone(failure.__cause__)
                    self.assertIsNone(failure.__context__)
        # Without the stand-in the same days derive normally.
        for recs, policies in days.values():
            self.derived(recs, policies)


# ---- R15 ----

class R15HealthDataFree(Checks):
    def captured(self, operation: str, given: dict) -> DailyStepsFailure:
        # assertRaises clears the traceback, so the failure is caught by hand while its traceback is attached.
        try:
            if operation == "derive":
                derive_daily_steps(**given)
            elif operation == "widened":
                with widened_count():
                    derive_daily_steps(**given)
            elif operation == "upstream":
                failure, _, _ = refused_upstream(given)
                if failure is not None:
                    return failure
            else:
                evidence_window(**given)
        except DailyStepsFailure as failure:
            return failure
        self.fail("no DailyStepsFailure was raised")

    def check_failure(self, failure: DailyStepsFailure, expected: str, given: dict) -> None:
        self.assertIs(type(failure), DailyStepsFailure)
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
        forbidden = input_objects(given)
        while tb is not None:
            for name, value in tb.tb_frame.f_locals.items():
                self.assertFalse(held(value, forbidden, set()), f"{tb.tb_frame.f_code.co_name}: {name}")
            tb = tb.tb_next

    def test_failures_carry_only_their_name(self) -> None:
        self.derived(marker_recs())
        cases = failure_cases()
        self.assertEqual({expected for _, _, expected, _ in cases}, set(FAILURES))
        for name, operation, expected, given in cases:
            with self.subTest(name, caller="none"):
                self.check_failure(self.captured(operation, given), expected, given)
            with self.subTest(name, caller="handling ValueError"):
                try:
                    raise ValueError(MARKER_ORIGIN, MARKER_COUNT, marker_recs())
                except ValueError:
                    failure = self.captured(operation, given)
                self.check_failure(failure, expected, given)
            with self.subTest(name, caller="handling JSONDecodeError"):
                try:
                    json.loads('{"origin": "%s", "count": %d,}' % (MARKER_ORIGIN, MARKER_COUNT))
                except json.JSONDecodeError:
                    failure = self.captured(operation, given)
                self.check_failure(failure, expected, given)

    def test_reprs_carry_no_values_times_or_origins(self) -> None:
        r = marker_recs()[0]
        real = ev(r)
        header = b'{"origin":"%s","count":%d,"instant":"%s"}' % (MARKER_ORIGIN.encode(), MARKER_COUNT,
                                                                   MARKER_START.encode())
        revision = StepsRevision(12, 11, PV, "none", header, b'{"count":%d}' % MARKER_COUNT)
        values = [
            real,
            real.last_revision,
            real.outcome,
            revision,
            StepsEvidence(5, MARKER_KIND, MARKER_ORIGIN, 11, "projection", None, True, revision),
            SelectionPolicy(77, "daily-steps", "steps", ((MARKER_KIND, MARKER_ORIGIN),), MARKER_POLICY_DATE,
                            MARKER_POLICY_DATE),
        ]
        for value in values:
            with self.subTest(type(value).__name__):
                for text in (repr(value), str(value)):
                    for marker in (MARKER_ORIGIN, MARKER_KIND, MARKER_START, str(MARKER_POLICY_DATE),
                                   "datetime.date", "+05:45", "b'", 'b"', "header_bytes", "body_bytes"):
                        self.assertNotIn(marker, text)
                    self.assertNotIn(str(MARKER_COUNT), text)
        # Identities, kinds, versions, and flags remain.
        text = repr(real)
        for shown in (str(MARKER_RECORD), "projection", "revision", PV, "False"):
            self.assertIn(shown, text)


# ---- R16 ----

SCALE_STATES = ("quarantine", "failed", "conflict", "policy-pending", "unmodeled", "failed-after-revision")


def scale_plan() -> list[tuple[Rec, int, tuple[str, ...]]]:
    """R16's day as 24,500 template records, each with the number of records that share its interval and the store
    states those records cycle through. Under a three-origin combination policy:

    - 20,000 single disjoint intervals: 19,980 of 3 s, 4 s apart, and 20 touching 5-minute buckets that end at the
      next local midnight;
    - 2,000 intervals of 4 s, 20 records each, that each also overlap two of the disjoint ones;
    - 1,000 crossings at both midnights, 40 records each;
    - 500 intervals from an excluded origin, 100 records each;
    - 1,000 intervals without a usable revision, 50 records each, in six store states.
    """
    rng = random.Random(16)
    origins = (ORIGIN_A, ORIGIN_B, ORIGIN_C)
    day_start = epoch_ns(utc_text(w("00:00"), "+00:00"))
    out = []

    def template(start: int, end: int, origin: str, copies: int = 1, states=("revision",)) -> None:
        out.append((Rec(len(out) + 1, ns_text(start), ns_text(end), rng.randrange(1, 1_000_001), origin,
                        "+00:00", "+00:00", None, states[0]), copies, tuple(states)))

    slot = 4 * NS
    for k in range(19_980):
        template(day_start + k * slot, day_start + k * slot + 3 * NS, rng.choice(origins))
    for k in range(20):
        end = day_start + DAY_NS - k * 300 * NS
        template(end - 300 * NS, end, rng.choice(origins))
    for k in rng.sample(range(19_979), 2_000):
        template(day_start + k * slot + 2 * NS, day_start + k * slot + 6 * NS, rng.choice(origins), 20)
    for k in range(1_000):
        at = day_start if k % 2 else day_start + DAY_NS
        template(at - rng.randrange(1, 300) * NS, at + rng.randrange(1, 300) * NS, rng.choice(origins), 40)
    for k in range(500):
        start = day_start + rng.randrange(0, 86_000) * NS
        template(start, start + 10 * NS, ORIGIN_D, 100)
    for k in range(1_000):
        start = day_start + rng.randrange(0, 86_000) * NS
        turn = k % len(SCALE_STATES)
        template(start, start + 10 * NS, rng.choice(origins), 50, SCALE_STATES[turn:] + SCALE_STATES[:turn])
    return out


def replicated(revision: StepsRevision, source: Rec, copy: Rec, source_digest: str | None = None) -> StepsRevision:
    """The source's real revision for a copy with another record identity and the same projection otherwise.

    Only the header values that the identity determines change: the record, selection, and evidence identities, the
    Source Identity, and the projection digest. They become what the processor writes for the copy, which the R16
    test confirms on a sample.
    """
    old, new = ids(source), ids(copy)
    header = revision.header_bytes
    for key, before, after in (
        ("record_id", source.record_id, copy.record_id),
        ("selection_id", old[0], new[0]),
        ("evidence_id", old[0] + 3, new[0] + 3),
        ("source_identity", f"synthetic-steps-{source.record_id}", f"synthetic-steps-{copy.record_id}"),
        ("projection_sha256", source_digest or sha(projection_bytes(source)), sha(projection_bytes(copy))),
    ):
        token = f'"{key}":"{before}"'.encode()
        assert header.count(token) == 1, key
        header = header.replace(token, f'"{key}":"{after}"'.encode())
    return StepsRevision(new[1], new[0], revision.processor_version, revision.policy_identity, header,
                         revision.body_bytes)


@functools.lru_cache(maxsize=1)
def scale_input() -> tuple[list[Rec], dict[int, StepsRevision], list[StepsEvidence]]:
    """The 200,000 scale records, their revisions, and their store facts. Each template's revision comes from the
    published processor; the other records sharing its interval get it under their own identities."""
    plan = scale_plan()
    rng = random.Random(61)
    free = list(range(len(plan) + 1, SCALE_SIZE + 1))
    rng.shuffle(free)
    identities = iter(free)
    recs, revisions = [], {}
    for template, copies, states in plan:
        revision = build_revision(template)
        digest = sha(projection_bytes(template))
        recs.append(template)
        revisions[template.record_id] = revision
        for k in range(1, copies):
            copy = dataclasses.replace(template, record_id=next(identities), state=states[k % len(states)])
            recs.append(copy)
            revisions[copy.record_id] = replicated(revision, template, copy, digest)
    rng.shuffle(recs)
    return recs, revisions, [facts(r, revisions[r.record_id]) for r in recs]


class R16Scale(Checks):
    def test_large_day_is_derived(self) -> None:
        recs, revisions, items = scale_input()
        self.assertEqual(len(items), SCALE_SIZE)
        self.assertEqual(len({r.record_id for r in recs}), SCALE_SIZE)
        # A replicated revision is exactly what the processor writes for its record.
        templates = {template.record_id for template, _, _ in scale_plan()}
        for r in random.Random(62).sample([r for r in recs if r.record_id not in templates], 64):
            real = build_revision(r)
            self.assertEqual((revisions[r.record_id].header_bytes, revisions[r.record_id].body_bytes),
                             (real.header_bytes, real.body_bytes))
            self.assertEqual(revisions[r.record_id], real)
        combination = [policy(70, (ORIGIN_A, ORIGIN_B, ORIGIN_C))]
        expected = model(DAY, recs, combination, POSITIONS, revisions=lambda r: revisions[r.record_id])
        timer = hasattr(signal, "setitimer") and hasattr(signal, "SIGALRM")
        if timer:
            def expire(signum, frame):
                raise ScaleTimeout(f"derive_daily_steps ran past {SCALE_LIMIT_SECONDS} s")
            previous = signal.signal(signal.SIGALRM, expire)
            signal.setitimer(signal.ITIMER_REAL, SCALE_LIMIT_SECONDS)
        try:
            start = time.perf_counter()
            result = derive_daily_steps(local_date=DAY, processor_version=PV, evidence=items, policies=combination,
                                        positions=POSITIONS)
            elapsed = time.perf_counter() - start
        finally:
            if timer:
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, previous)
        self.assertLess(elapsed, SCALE_LIMIT_SECONDS)
        self.check_summary(result, expected, readable=False)
        coverage = result.header.coverage
        self.assertGreater(coverage.contributing, 15_000)
        self.assertGreater(coverage.unresolved, 80_000)
        self.assertGreater(sum(dataclasses.astuple(coverage)), 140_000)
        self.assertEqual(result.header.evidence_conditions, ("source-conflict", "unallocatable-interval"))


if __name__ == "__main__":
    unittest.main()
