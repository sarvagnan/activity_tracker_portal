"""Acceptance tests for `derive-sleep-summary@1`.

Requirement numbers refer to `packs/derive-sleep-summary-1.spec.md`. Every Canonical Revision is built by running the
published `interpret_source_projection.interpret` with `interpret_sleep_session.PROCESSOR` on a synthetic projection/v1
Sleep Session projection, so its header and body bytes are exactly what the processor emits. Record identities,
origins, instants, stages, titles, notes, Source Identities, and policies are synthetic. Expected summaries come from a
short model of R6-R13 written in this file over integer nanoseconds, computed from the fixture facts, and are compared
as RFC 8785 header, manifest, and body bytes that this file encodes itself, never from the unit's own output. Marker
values prove that failures, tracebacks, and reprs carry no input.
"""

from __future__ import annotations

import collections
import collections.abc
import dataclasses
import functools
import hashlib
import importlib.resources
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
import zoneinfo
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import tzdata

from activity_tracker_portal import summary_contract
from activity_tracker_portal.derive_sleep_summary import (
    ASLEEP_CODES,
    AWAKE_CODES,
    DERIVATION_VERSION,
    FAILURES,
    MEASURE,
    RECORD_TYPE,
    SUPPORTED_PROCESSOR_VERSIONS,
    UNCLASSIFIED_CODES,
    WINDOW_DAYS,
    SelectionPolicy,
    SleepEvidence,
    SleepOutcome,
    SleepSummaryFailure,
    derive_sleep_summary,
    evidence_window,
)
from activity_tracker_portal.interpret_sleep_session import PROCESSOR
from activity_tracker_portal.interpret_source_projection import (
    CanonicalRevision,
    FallbackTimezonePolicy,
    ProcessingInput,
    interpret,
)

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
CONTRACT = json.loads((ROOT / "governance/scopes/derive-sleep-summary.1.json").read_text(encoding="utf-8"))
EFFECTS = json.loads((ROOT / "packs/derive-sleep-summary-1.effects.json").read_text(encoding="utf-8"))
SCOPE_MAP = (ROOT / "docs/governance/scope-map.md").read_text(encoding="utf-8")
PROJECTION_MODEL = json.loads((ROOT / "projection/v1/model.json").read_text(encoding="utf-8"))
POSITIVE = json.loads((ROOT / "projection/v1/vectors/positive.json").read_text(encoding="utf-8"))["vectors"]
SLEEP_VECTORS = {vector["name"]: vector for vector in POSITIVE if vector["record_type"] == "sleep-session"}

V1 = "derive-sleep-summary@1"
VERSION = "interpret-sleep-session@1"
INVALID = "sleep-summary-input-invalid"
UNSUPPORTED = "sleep-summary-processor-unsupported"
PENDING = "sleep-summary-evidence-pending"
VIOLATED = "sleep-summary-invariant-violated"
STANDINGS = ("contributing", "unresolved", "in-conflict", "policy-pending", "failed", "quarantined")

HC = "health-connect"
# Another source-system kind, as in the sibling Weight pack. Its records share origin strings with Health Connect
# ones but are other origins: an origin is the (source_system_kind, origin) pair.
OTHER_KIND = "synthetic-kind"
ORIGIN_A = "org.synthetic.sleep.alpha"
ORIGIN_B = "org.synthetic.sleep.beta"
ORIGIN_C = "org.synthetic.sleep.gamma"
SDK = "androidx.health.connect:connect-client:1.1.0"
LMT = "2026-01-20T09:00:00.123456789Z"
LMT_TIME = datetime(2026, 1, 20, 9, 0, 0, 123456, tzinfo=timezone.utc)
UTC = timezone.utc

NS = 10**9
MIN = 60 * NS
HOUR = 3600 * NS
DAY_NS = 86400 * NS
EPOCH_ORDINAL = date(1970, 1, 1).toordinal()
DAY = date(2026, 1, 16)
ONE = timedelta(days=1)

ASLEEP = frozenset((2, 4, 5, 6))
AWAKE = frozenset((1, 3, 7))
CLASS = {code: ("asleep" if code in ASLEEP else "awake" if code in AWAKE else None) for code in range(8)}

# Markers: no failure, traceback, or repr may show them.
MARKER_RECORD = 8_314_159_265
MARKER_ORIGIN = "org.synthetic.origin-marker"
MARKER_KIND = "synthetic-kind-marker"
MARKER_TITLE = "synthetic-health-marker"
MARKER_IDENTITY = "synthetic-identity-marker-0001"
MARKER_DAY = date(2026, 3, 14)
MARKER_FRACTION = 535_897_932

# R14's limit. A reference implementation derives the 100,000-stage day in 1.1 to 1.3 s on the drafting machine
# (Apple M2); the limit is about 46 times the slowest of those runs.
LARGE_SESSIONS = 200
LARGE_STAGES = 500
LARGE_LIMIT_SECONDS = 60.0


# ---- Time, in exact integer nanoseconds ----

def at(day: date, hour: int = 0, minute: int = 0, second: int = 0, nanos: int = 0) -> int:
    """Nanoseconds since the Unix epoch of a UTC wall time on `day`; hours may be negative or past 24."""
    days = day.toordinal() - EPOCH_ORDINAL
    return (days * 86400 + hour * 3600 + minute * 60 + second) * NS + nanos


def text_of(ns: int, width: int | None = None) -> str:
    """RFC 3339 UTC text of `ns`, with `width` fraction digits, or the shortest exact width when None."""
    seconds, fraction = divmod(ns, NS)
    days, rest = divmod(seconds, 86400)
    day = date.fromordinal(days + EPOCH_ORDINAL)
    hour, rest = divmod(rest, 3600)
    minute, second = divmod(rest, 60)
    digits = f"{fraction:09d}"
    if width is None:
        width = 0 if fraction == 0 else 3 if fraction % 10**6 == 0 else 6 if fraction % 1000 == 0 else 9
    if width not in (0, 3, 6, 9) or digits[width:] != "0" * (9 - width):
        raise ValueError(width)
    tail = "." + digits[:width] if width else ""
    return f"{day.year:04d}-{day.month:02d}-{day.day:02d}T{hour:02d}:{minute:02d}:{second:02d}{tail}Z"


def offset_text(minutes: int) -> str:
    sign = "-" if minutes < 0 else "+"
    return f"{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


@functools.lru_cache(maxsize=None)
def zone(name: str) -> zoneinfo.ZoneInfo:
    # The published tzdata package, never the host database.
    with importlib.resources.files("tzdata.zoneinfo").joinpath(*name.split("/")).open("rb") as stream:
        return zoneinfo.ZoneInfo.from_file(stream, key=name)


def local_date_of(ns: int, offset: int | None, zone_name: str | None) -> date:
    if offset is not None:
        return date.fromordinal(EPOCH_ORDINAL + (ns + offset * MIN) // DAY_NS)
    instant = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=ns // 1000)
    return instant.astimezone(zone(zone_name)).date()


def fallback_id(zone_name: str) -> str:
    return "synthetic-fallback-" + zone_name.replace("/", "-").lower()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---- The suite's own RFC 8785 encoder ----

def canonical(value) -> str:
    """RFC 8785 text of a JSON value of null, booleans, integers, strings, lists, and objects."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        if abs(value) > 2**53 - 1:
            raise ValueError("integer beyond binary64")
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


# ---- Synthetic Sleep Sessions, interpreted by the published processor ----

@dataclasses.dataclass(frozen=True)
class Night:
    """The fixture facts of one Sleep Session Source Record: its session, its stages, and its evidence facts.

    `stages` holds (start_ns, end_ns, code) in source order. Offsets are minutes, or None to let the fallback `zone`
    attribute that endpoint. `outcome` is the latest outcome's kind, or None. `ids` overrides the selection, outcome,
    and last-revision identities. `kind` is the record's source-system kind.
    """

    record_id: int
    start: int
    end: int
    stages: tuple = ()
    origin: str = ORIGIN_A
    start_offset: int | None = 0
    end_offset: int | None = 0
    zone: str | None = None
    selection: str = "projection"
    outcome: str | None = "revision"
    job_failed: bool = False
    title: str | None = None
    notes: str | None = None
    identity: str | None = None
    ids: tuple = ()
    width: int | None = None
    kind: str = HC

    @property
    def selection_id(self) -> int:
        return self.ids[0] if self.ids else 50_000 + self.record_id

    @property
    def outcome_id(self) -> int:
        return self.ids[1] if self.ids else 90_000 + self.record_id

    @property
    def revision_id(self) -> int:
        if self.outcome == "revision":
            return self.outcome_id
        return self.ids[2] if self.ids else 70_000 + self.record_id

    @property
    def revision_selection_id(self) -> int:
        # A last revision that is not the current outcome came from an earlier selection.
        return self.selection_id if self.outcome == "revision" else max(1, self.selection_id - 1)

    @property
    def start_text(self) -> str:
        return text_of(self.start, self.width)

    @property
    def end_text(self) -> str:
        return text_of(self.end, self.width)

    @property
    def wake(self) -> date:
        return local_date_of(self.end, self.end_offset, self.zone)

    @property
    def start_date(self) -> date:
        return local_date_of(self.start, self.start_offset, self.zone)

    @property
    def policy_identity(self) -> str:
        if self.start_offset is not None and self.end_offset is not None:
            return "none"
        return "fallback-timezone:" + json.dumps([[fallback_id(self.zone)], tzdata.IANA_VERSION],
                                                 ensure_ascii=False, separators=(",", ":"))

    @property
    def usable(self) -> bool:
        return self.selection == "projection" and self.outcome == "revision" and not self.job_failed

    @property
    def pending(self) -> bool:
        return self.selection == "projection" and self.outcome is None and not self.job_failed


def projection_bytes(night: Night, identity: str) -> bytes:
    record: dict = {"start_time": night.start_text}
    if night.start_offset is not None:
        record["start_zone_offset"] = offset_text(night.start_offset)
    record["end_time"] = night.end_text
    if night.end_offset is not None:
        record["end_zone_offset"] = offset_text(night.end_offset)
    if night.title is not None:
        record["title"] = night.title
    if night.notes is not None:
        record["notes"] = night.notes
    record["stages"] = [{"start_time": text_of(s), "end_time": text_of(e), "stage": code}
                        for s, e, code in night.stages]
    projection = {
        "record_type": "sleep-session",
        "projection_schema_version": 1,
        "projection_implementation_version": "0.1.0-synthetic",
        "sdk_version": SDK,
        "provider_version": "synthetic-provider-1",
        "metadata": {
            "id": identity,
            "data_origin": {"package_name": night.origin},
            "last_modified_time": LMT,
            "client_record_id": "synthetic-client-record",
            "client_record_version": "3",
            "recording_method": 2,
            "device": {"type": 1, "manufacturer": "Synthetic Devices", "model": "SD-1"},
        },
        "record": record,
    }
    return json.dumps(projection, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


@functools.lru_cache(maxsize=None)
def interpreted(night: Night, record_id: int, selection_id: int) -> CanonicalRevision:
    identity = night.identity or f"synthetic-identity-{record_id}"
    data = projection_bytes(night, identity)
    policies = [FallbackTimezonePolicy(fallback_id(night.zone), None, night.zone)] if night.zone else []
    result = interpret(ProcessingInput(HC, night.origin, "sleep-session", identity, record_id, selection_id,
                                       selection_id + 7, sha(data), LMT_TIME, 1, data), PROCESSOR, policies)
    if type(result) is not CanonicalRevision:
        raise AssertionError(f"fixture is not a Canonical Revision: {result!r}")
    # Fixture checks: the processor attributed the dates and identity the suite computed.
    if (result.header.time.end.local_date, result.header.time.start.local_date, result.policy_identity) != (
            night.wake, night.start_date, night.policy_identity):
        raise AssertionError("fixture attribution differs from the suite's")
    return result


def revision_of(night: Night, outcome_id: int, selection_id: int) -> SleepOutcome:
    revision = interpreted(night, night.record_id, selection_id)
    header = revision.header_bytes
    if night.kind != HC:
        # The published processor writes only Health Connect revisions; the header names the record's own kind.
        header = encoded({**json.loads(header), "source_system_kind": night.kind})
    return SleepOutcome(outcome_id, "revision", revision.processor_version, revision.policy_identity, header,
                        revision.body_bytes)


def evidence_of(night: Night) -> SleepEvidence:
    last = revision_of(night, night.revision_id, night.revision_selection_id)
    if night.outcome == "revision":
        outcome = last
    elif night.outcome is None:
        outcome = None
    else:
        outcome = SleepOutcome(night.outcome_id, night.outcome, VERSION, night.policy_identity, None, None)
    return SleepEvidence(night.record_id, night.kind, night.origin, night.selection_id, night.selection, outcome,
                         night.job_failed, last)


def with_stale_last_revision(item: Night, days: int = -3) -> SleepEvidence:
    """The record's evidence with a separate, earlier last revision: the same record placed `days` away.

    The published store gives a record whose outcome is a revision that same revision as its last revision; this
    input separates them, so the placing revision and a non-placing one can be told apart."""
    shift = days * DAY_NS
    earlier = dataclasses.replace(item, start=item.start + shift, end=item.end + shift,
                                  stages=tuple((s + shift, e + shift, code) for s, e, code in item.stages))
    stale = revision_of(earlier, item.outcome_id - 10_000, max(1, item.selection_id - 1))
    return dataclasses.replace(evidence_of(item), last_revision=stale)


def standing(night: Night, standing_name: str) -> Night:
    """The same session with the evidence facts of a standing."""
    facts = {
        "contributing": dict(selection="projection", outcome="revision", job_failed=False),
        "in-conflict": dict(selection="conflict", outcome=None, job_failed=False),
        "failed": dict(selection="projection", outcome=None, job_failed=True),
        "failed-after-revision": dict(selection="projection", outcome="revision", job_failed=True),
        "failed-after-quarantine": dict(selection="projection", outcome="quarantine", job_failed=True),
        "quarantined": dict(selection="projection", outcome="quarantine", job_failed=False),
        "policy-pending": dict(selection="projection", outcome="policy-pending", job_failed=False),
        "unmodeled": dict(selection="projection", outcome="unmodeled", job_failed=False),
        "pending": dict(selection="projection", outcome=None, job_failed=False),
        "conflict-after-failure": dict(selection="conflict", outcome=None, job_failed=True),
    }[standing_name]
    return dataclasses.replace(night, **facts)


def night(record_id: int, day: date = DAY, origin: str = ORIGIN_A, shift: int = 0, **changes) -> Night:
    """A 22:00-06:30 UTC night ending on `day`, offset +00:00, with gaps and two classes, moved by `shift`.

    The stages keep their absolute times and are clipped to the moved session, so moved copies overlap the original
    in the same class at every instant: they union and never conflict."""
    stages = (
        (at(day, -2), at(day, -1), 4),
        (at(day, -1), at(day, 1), 5),
        (at(day, 1, 30), at(day, 3), 6),
        (at(day, 3), at(day, 3, 20), 1),
        (at(day, 4), at(day, 6), 2),
    )
    start, end = at(day, -2) + shift, at(day, 6, 30) + shift
    clipped = tuple((max(s, start), min(e, end), c) for s, e, c in stages if max(s, start) < min(e, end))
    base = Night(record_id, start, end, clipped, origin)
    return dataclasses.replace(base, **changes)


def simple(record_id: int, start: int, end: int, *stages, origin: str = ORIGIN_A, **changes) -> Night:
    return Night(record_id, start, end, tuple(stages), origin, **changes)


def policy(policy_id: int, *origins, first: date | None = None, last: date | None = None) -> SelectionPolicy:
    """A policy over Health Connect origins, or over (kind, origin) pairs given as tuples."""
    pairs = tuple(origin if isinstance(origin, tuple) else (HC, origin) for origin in origins)
    return SelectionPolicy(policy_id, pairs, first, last)


POSITIONS = (
    summary_contract.DeliveryPosition("installation-b", 7, datetime(2026, 1, 16, 7, tzinfo=UTC),
                                      datetime(2026, 1, 16, 7, 0, 2, tzinfo=UTC)),
    summary_contract.DeliveryPosition(
        "installation-a", 41, datetime(2026, 1, 16, 12, 30, tzinfo=timezone(timedelta(hours=5, minutes=30))),
        datetime(2026, 1, 16, 12, 30, 0, 500, tzinfo=timezone(timedelta(hours=5, minutes=30)))),
)


# ---- Independent model of R6-R13 ----

def policy_for(policies, day: date):
    for item in policies:
        if (item.first_date is None or item.first_date <= day) and (item.last_date is None or day <= item.last_date):
            return item
    return None


def admitted(item: Night, policies) -> bool:
    chosen = policy_for(policies, item.wake)
    return chosen is None or (item.kind, item.origin) in chosen.origins


def overlap(first: Night, second: Night) -> bool:
    return max(first.start, second.start) < min(first.end, second.end)


def merged(item: Night, klass: str) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for s, e in sorted((s, e) for s, e, code in item.stages if CLASS[code] == klass):
        if out and s < out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [tuple(pair) for pair in out]


def meets(xs, ys) -> bool:
    i = j = 0
    while i < len(xs) and j < len(ys):
        if max(xs[i][0], ys[j][0]) < min(xs[i][1], ys[j][1]):
            return True
        if xs[i][1] <= ys[j][1]:
            i += 1
        else:
            j += 1
    return False


def conflicting(first: Night, second: Night) -> bool:
    """Whether an asleep stage of one overlaps an awake stage of the other; `second` may be `first`."""
    return (meets(merged(first, "asleep"), merged(second, "awake"))
            or meets(merged(first, "awake"), merged(second, "asleep")))


def figures(sessions) -> dict:
    """R13's figures for a set of sessions, by a sweep over every boundary, as exact integers."""
    deltas: dict[int, list[int]] = collections.defaultdict(lambda: [0] * 9)
    for item in sessions:
        deltas[item.start][8] += 1
        deltas[item.end][8] -= 1
        for s, e, code in item.stages:
            deltas[s][code] += 1
            deltas[e][code] -= 1
    counts = [0] * 9
    totals = collections.Counter()
    per_code: collections.Counter = collections.Counter()
    points = sorted(deltas)
    for here, following in zip(points, points[1:]):
        for index, change in enumerate(deltas[here]):
            counts[index] += change
        length = following - here
        if counts[8] == 0:
            continue
        codes = [code for code in range(8) if counts[code]]
        totals["covered"] += length
        if not codes:
            totals["unstaged"] += length
        elif len(codes) == 1:
            per_code[codes[0]] += length
        else:
            totals["mixed"] += length
        has_asleep = any(code in ASLEEP for code in codes)
        has_awake = any(code in AWAKE for code in codes)
        assert not (has_asleep and has_awake), "contributing sessions never conflict"
        totals["asleep" if has_asleep else "awake" if has_awake else "unclassified"] += length
    return {
        "covered": totals["covered"],
        "asleep_ns": str(totals["asleep"]),
        "awake_ns": str(totals["awake"]),
        "unclassified_ns": str(totals["unclassified"]),
        "unstaged_ns": str(totals["unstaged"]),
        "mixed_stage_ns": str(totals["mixed"]),
        "stage_ns": {str(code): str(per_code[code]) for code in sorted(per_code)},
    }


def body_value(contributing) -> dict:
    ordered = sorted(contributing, key=lambda item: (item.start, item.end, item.record_id))
    sessions = []
    for item in ordered:
        own = figures([item])
        assert own.pop("covered") == item.end - item.start
        sessions.append({"record_id": str(item.record_id), "start_time": item.start_text, "end_time": item.end_text,
                         "duration_ns": str(item.end - item.start), **own})
    totals = figures(ordered)
    covered = totals.pop("covered")
    overlapping = sum(1 for item in ordered if any(other is not item and overlap(item, other) for other in ordered))
    totals.update({
        "session_count": len(ordered),
        "overlapping_session_count": overlapping,
        "covered_ns": str(covered),
        "overlap_ns": str(sum(item.end - item.start for item in ordered) - covered),
    })
    return {"sessions": sessions, "totals": totals}


@dataclasses.dataclass(frozen=True)
class Expected:
    failure: str | None
    entries: tuple = ()
    reported: tuple = ()
    body: dict | None = None
    header_bytes: bytes = b""
    evidence_bytes: bytes = b""
    body_bytes: bytes | None = None


def utc_text(value: datetime) -> str:
    value = value.astimezone(UTC)
    return (f"{value.year:04d}-{value.month:02d}-{value.day:02d}T{value.hour:02d}:{value.minute:02d}:"
            f"{value.second:02d}.{value.microsecond:06d}Z")


def model(local_date: date, nights, policies=(), positions=POSITIONS) -> Expected:
    nights, policies = list(nights), list(policies)
    placed = [item for item in nights if item.wake == local_date and admitted(item, policies)]
    day = [item for item in placed if item.usable]
    neighbours = [item for item in nights if item.wake != local_date and item.usable and admitted(item, policies)]
    # R8: a record still being processed stops the derivation.
    if any(item.pending for item in placed) or any(
            item.wake != local_date and item.pending and admitted(item, policies) and any(overlap(item, x) for x in day)
            for item in nights):
        return Expected(PENDING)
    unresolved: set[int] = set()
    reported: set[str] = set()
    chosen = policy_for(policies, local_date)
    # R7: several origins without a policy.
    if chosen is None and len({(item.kind, item.origin) for item in day}) >= 2:
        unresolved.update(item.record_id for item in day)
        reported.add("selection-unresolved")
    # R10: a differently classified overlap on the wake date.
    for first in day:
        for second in day:
            if first.record_id <= second.record_id and (first is second or overlap(first, second)) \
                    and conflicting(first, second):
                unresolved.update((first.record_id, second.record_id))
                reported.add("classification-conflict")
    # R11: an overlap with an eligible session of another wake date.
    for item in day:
        for other in neighbours:
            if overlap(item, other):
                unresolved.add(item.record_id)
                reported.add("unallocatable-interval")
                if conflicting(item, other):
                    reported.add("classification-conflict")
    entries = []
    for item in placed:
        if item.selection == "conflict":
            entry = (item.record_id, item.selection_id, None, "in-conflict", None, None)
        elif item.job_failed:
            entry = (item.record_id, item.selection_id, None, "failed", VERSION, None)
        else:
            name = {"quarantine": "quarantined", "policy-pending": "policy-pending", "unmodeled": "unresolved",
                    "revision": "unresolved" if item.record_id in unresolved else "contributing"}[item.outcome]
            entry = (item.record_id, item.selection_id, item.outcome_id, name, VERSION, item.policy_identity)
        entries.append(entry)
    entries.sort()
    contributing = [item for item in day if item.record_id not in unresolved]
    body = body_value(contributing) if contributing else None
    body_bytes = encoded(body) if body is not None else None

    counts = collections.Counter(entry[3] for entry in entries)
    if body is not None:
        state = "partial" if any(counts[name] for name in STANDINGS[1:]) else "measured"
    elif not entries:
        state = "missing"
    else:
        state = next(name for name in ("failed", "quarantined", "policy-pending", "unresolved")
                     if counts[name] or (name == "unresolved" and counts["in-conflict"]))
    conditions = set(reported)
    if counts["in-conflict"]:
        conditions.add("source-conflict")
    if any(entry[3] == "contributing" and entry[5] != "none" for entry in entries):
        conditions.add("inferred-attribution")
    evidence_bytes = encoded({
        "contract_version": "summary-contract@1",
        "evidence": [{"record_id": str(e[0]), "selection_id": str(e[1]),
                      "outcome_id": None if e[2] is None else str(e[2]), "standing": e[3],
                      "processor_version": e[4], "policy_identity": e[5]} for e in entries],
    })
    ordered_positions = sorted(positions, key=lambda p: p.installation_id)
    header = {
        "contract_version": "summary-contract@1",
        "derivation_version": V1,
        "measure": "sleep-summary",
        "record_type": "sleep-session",
        "local_date": local_date.isoformat(),
        "processor_version": VERSION,
        "source_selection_policy": None if chosen is None else str(chosen.policy_id),
        "fallback_timezone_identities": sorted({e[5] for e in entries if e[5] not in (None, "none")}),
        "primary_state": state,
        "evidence_conditions": sorted(conditions),
        "coverage": {name: counts[name] for name in STANDINGS},
        "watermark": {
            "evidence_set_sha256": sha(evidence_bytes),
            "positions": [{"installation_id": p.installation_id, "sequence": str(p.sequence),
                           "receipt_time": utc_text(p.receipt_time), "processed_at": utc_text(p.processed_at)}
                          for p in ordered_positions],
        },
        "body_sha256": None if body_bytes is None else sha(body_bytes),
    }
    return Expected(None, tuple(entries), tuple(sorted(reported)), body, encoded(header), evidence_bytes, body_bytes)


def window_model(local_date: date, nights) -> tuple[date, date]:
    first = min([item.start_date for item in nights if item.wake == local_date] + [local_date])
    low = date.fromordinal(max(1, first.toordinal() - 2))
    high = date.fromordinal(min(date.max.toordinal(), local_date.toordinal() + 2))
    return low, high


# ---- Reading a summary ----

def standings_of(summary) -> dict[int, str]:
    return {int(entry["record_id"]): entry["standing"] for entry in json.loads(summary.evidence_bytes)["evidence"]}


def body_of(summary) -> dict | None:
    return None if summary.body_bytes is None else json.loads(summary.body_bytes)


# ---- Generated days ----

OFFSETS = (0, 0, 0, 330, -300, 600, -720, 840, 345)


def class_at(ns: int) -> str:
    """The class most stages at `ns` follow, so overlapping sessions usually agree and sometimes conflict."""
    return "awake" if (ns // (40 * MIN)) % 5 == 3 else "asleep"


def generated_stages(rng: random.Random, start: int, end: int) -> tuple:
    stages = []
    cursor = start
    while cursor < end:
        # A stage never crosses the class grid, so sessions that overlap usually agree on the class.
        boundary = (cursor // (40 * MIN) + 1) * 40 * MIN
        length = min(end - cursor, boundary - cursor,
                     rng.choice((5 * MIN, 17 * MIN + 1, 30 * MIN, 45 * MIN, 90 * MIN + 250_000_000)))
        if rng.random() < 0.15:
            cursor += length
            continue
        if rng.random() < 0.1:
            code = 0
        elif class_at(cursor) == "asleep":
            code = rng.choice((2, 4, 4, 5, 6))
        else:
            code = rng.choice((1, 3, 7))
        stages.append((cursor, cursor + length, code))
        cursor += length
    if stages and rng.random() < 0.2:
        # An overlapping stage inside the session: usually the same class, sometimes not.
        s, e, code = rng.choice(stages)
        middle = s + (e - s) // 2
        stages.append((middle, min(end, middle + rng.choice((10 * MIN, 60 * MIN))),
                       rng.choice((code, code, 0, 1, 5))))
    if rng.random() < 0.3:
        rng.shuffle(stages)
    return tuple(stages)


def generated_nights(seed: int) -> list[Night]:
    rng = random.Random(seed)
    nights: list[Night] = []
    record_id = rng.choice((1, 8, 95))
    usual = rng.choice(OFFSETS)
    for _ in range(rng.choice((1, 3, 6, 12, 20, 28))):
        if nights and rng.random() < 0.2:
            start = rng.choice(nights).end
        elif nights and rng.random() < 0.25:
            other = rng.choice(nights)
            start = other.start + rng.randrange(0, 3 * HOUR, MIN)
        else:
            start = at(DAY, -40) + rng.randrange(0, 64) * 90 * MIN + rng.choice((0, 0, 1, 250_000_000, 123_456_789))
        end = start + rng.choice((30 * MIN, 2 * HOUR, 7 * HOUR + 1, 9 * HOUR, 45 * MIN + 17, 13 * HOUR))
        offset = usual if rng.random() < 0.85 else rng.choice(OFFSETS)
        end_offset = offset if rng.random() < 0.9 else rng.choice(OFFSETS)
        roll = rng.random()
        facts = "contributing" if roll < 0.72 else rng.choice((
            "in-conflict", "failed", "failed-after-revision", "quarantined", "policy-pending", "unmodeled"))
        origin = rng.choices((ORIGIN_A, ORIGIN_B, ORIGIN_C), (0.8, 0.12, 0.08))[0]
        nights.append(standing(Night(record_id, start, end, generated_stages(rng, start, end), origin, offset,
                                     end_offset), facts))
        record_id += rng.choice((1, 1, 2, 9))
    # In a quarter of the histories, some records share an origin string under another source-system kind.
    kinds = random.Random(seed + 77_777)
    if kinds.random() < 0.25:
        nights = [dataclasses.replace(item, kind=OTHER_KIND) if kinds.random() < 0.35 else item for item in nights]
    return nights


def generated_policies(seed: int) -> list[SelectionPolicy]:
    rng = random.Random(seed * 7 + 3)
    extra = random.Random(seed * 7 + 5)
    if rng.random() < 0.5:
        return []
    out = []
    cursor = DAY - timedelta(days=rng.randrange(1, 4))
    for index in range(rng.randrange(1, 4)):
        length = rng.randrange(0, 3)
        origins = rng.choice(((ORIGIN_A,), (ORIGIN_B,), (ORIGIN_A, ORIGIN_B), (ORIGIN_A, ORIGIN_B, ORIGIN_C)))
        # Some policies also list, or list only, origin A under the other kind.
        roll = extra.random()
        if roll < 0.15:
            origins = origins + ((OTHER_KIND, ORIGIN_A),)
        elif roll < 0.3:
            origins = ((OTHER_KIND, ORIGIN_A),)
        first = None if index == 0 and rng.random() < 0.3 else cursor
        out.append(policy(700 + index, *origins, first=first, last=cursor + timedelta(days=length)))
        cursor = cursor + timedelta(days=length + rng.randrange(1, 3))
    return out


GENERATED_SEEDS = range(40)
GENERATED_DATES = tuple(DAY + timedelta(days=k) for k in range(-3, 4))


# ---- The large day of R14 ----

def large_nights() -> list[Night]:
    """200 sessions of 500 stages, one per second, all ending on DAY, alternating two origins, each overlapping several.

    Each second's class follows the absolute time, so overlapping sessions agree on it, while their codes within the
    class differ, giving mixed-stage time; part of some seconds is a gap, and some seconds are unknown."""
    nights = []
    base = at(DAY, 1)
    for k in range(LARGE_SESSIONS):
        start = base + k * 120 * NS
        stages = []
        for j in range(LARGE_STAGES):
            s = start + j * NS
            second = (s - base) // NS
            # Part of every eleventh second is a gap.
            length = 900_000_000 if (second + k) % 11 == 0 else NS
            if second % 13 == 0:
                code = 0
            elif (second // 7) % 5 == 0:
                code = (1, 3, 7)[k % 3]
            else:
                code = (2, 4, 5, 6)[k % 4]
            stages.append((s, s + length, code))
        nights.append(Night(k + 1, start, start + LARGE_STAGES * NS + 1, tuple(stages), (ORIGIN_A, ORIGIN_B)[k % 2]))
    return nights


class LargeTimeout(BaseException):
    """Raised by the timer when the derivation runs past R14's limit."""


# ---- Scenarios run across processes (R2) ----

@functools.lru_cache(maxsize=None)
def scenario_cases() -> tuple:
    """Calls to compare across processes, each (operation, keyword arguments); building them runs the processor."""
    combination = policy(5, ORIGIN_A, ORIGIN_B, first=DAY - ONE, last=DAY + ONE)
    mixed = [night(1), night(2, origin=ORIGIN_B, shift=30 * MIN), standing(night(3), "quarantined"),
             standing(night(4), "in-conflict"), standing(night(5), "failed-after-revision"),
             standing(night(6), "unmodeled"), night(7, DAY - ONE),
             simple(8, at(DAY, 7), at(DAY, 8), (at(DAY, 7), at(DAY, 7, 30), 1), (at(DAY, 7, 10), at(DAY, 7, 20), 2))]
    evidence = [evidence_of(item) for item in mixed]
    cross = [simple(11, at(DAY, -1), at(DAY, 2), (at(DAY, -1), at(DAY, 2), 4)),
             simple(12, at(DAY, 1), at(DAY, 4), (at(DAY, 1), at(DAY, 4), 1), start_offset=-300, end_offset=-300)]
    cross_evidence = [evidence_of(item) for item in cross]
    pending = evidence + [evidence_of(standing(night(9), "pending"))]
    bad = evidence + [dataclasses.replace(evidence[0], record_id=99, origin="")]
    cases = []
    for day in (DAY - ONE, DAY, DAY + ONE):
        for policies in ((), (combination,)):
            cases.append(("derive", dict(local_date=day, processor_version=VERSION, evidence=frozenset(evidence),
                                         policies=frozenset(policies), positions=POSITIONS)))
        cases.append(("derive", dict(local_date=day, processor_version=VERSION, evidence=tuple(cross_evidence),
                                     policies=(), positions=POSITIONS)))
        cases.append(("window", dict(local_date=day, evidence=frozenset(evidence + cross_evidence))))
    for kwargs in (
        dict(local_date=DAY, processor_version=VERSION, evidence=tuple(bad), policies=(), positions=POSITIONS),
        dict(local_date=DAY, processor_version=VERSION, evidence=tuple(pending), policies=(), positions=POSITIONS),
        dict(local_date=DAY, processor_version="interpret-sleep-session@2", evidence=(), policies=(),
             positions=POSITIONS),
        dict(local_date=DAY, processor_version=VERSION, evidence=tuple(evidence), policies=(), positions=()),
        dict(local_date=DAY, processor_version=VERSION, evidence=tuple(evidence), policies=(combination, combination),
             positions=POSITIONS),
    ):
        cases.append(("derive", kwargs))
    cases.append(("window", dict(local_date=DAY, evidence=tuple(bad))))
    return tuple(cases)


def scenario_text(cases=None) -> str:
    """Every scenario call's result, or its failure's arguments, rendered as text."""
    out = []
    for operation, kwargs in (scenario_cases() if cases is None else cases):
        try:
            if operation == "derive":
                summary = derive_sleep_summary(**kwargs)
                out.append([summary.header_bytes.decode(), summary.evidence_bytes.decode(),
                            None if summary.body_bytes is None else summary.body_bytes.decode(),
                            summary.summary_sha256, repr(summary.header)])
            else:
                low, high = evidence_window(**kwargs)
                out.append([low.isoformat(), high.isoformat()])
        except SleepSummaryFailure as failure:
            out.append(list(failure.args))
    return json.dumps(out)


def run_python(code: str, env_updates: dict[str, str]) -> tuple[str, str]:
    env = dict(os.environ)
    env.update(env_updates)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(HERE), env.get("PYTHONPATH", "")]))
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=str(ROOT),
                          timeout=300)
    if done.returncode != 0:
        raise AssertionError(f"subprocess failed ({done.returncode}):\n{done.stderr[-3000:]}")
    return done.stdout, done.stderr


# ---- Health-data-free failures (R15) ----

def marker_nights() -> list[Night]:
    start = at(MARKER_DAY, -2, 0, 26, MARKER_FRACTION)
    first = Night(MARKER_RECORD, start, at(MARKER_DAY, 6, 30),
                  ((start, at(MARKER_DAY, 2), 4), (at(MARKER_DAY, 2), at(MARKER_DAY, 3, 0, 0, MARKER_FRACTION), 1)),
                  MARKER_ORIGIN, title=MARKER_TITLE, notes=MARKER_TITLE, identity=MARKER_IDENTITY)
    return [
        first,
        standing(dataclasses.replace(first, record_id=MARKER_RECORD + 1, identity=MARKER_IDENTITY + "-b"),
                 "quarantined"),
        standing(dataclasses.replace(first, record_id=MARKER_RECORD + 2, identity=MARKER_IDENTITY + "-c"),
                 "in-conflict"),
    ]


def marker_texts() -> tuple[str, ...]:
    texts = {MARKER_ORIGIN, MARKER_KIND, MARKER_TITLE, MARKER_IDENTITY, str(MARKER_FRACTION),
             MARKER_DAY.isoformat(), "2026, 3, 14", "2026, 3, 13"}
    texts.update(str(MARKER_RECORD + k) for k in range(4))
    return tuple(sorted(texts))


def marker_arguments(**changes) -> dict:
    evidence = [evidence_of(item) for item in marker_nights()]
    arguments = dict(local_date=date(MARKER_DAY.year, MARKER_DAY.month, MARKER_DAY.day), processor_version=VERSION,
                     evidence=evidence, policies=[policy(MARKER_RECORD + 3, MARKER_ORIGIN, first=MARKER_DAY,
                                                         last=MARKER_DAY)],
                     positions=list(POSITIONS))
    arguments.update(changes)
    return arguments


def failure_cases() -> list[tuple[str, str, dict, str]]:
    """Each malformed input among marker evidence: (name, operation, keyword arguments, expected failure)."""
    good = marker_arguments()["evidence"]
    first, second = good[0], good[1]
    header = json.loads(first.outcome.header_bytes)

    def with_(item):
        return good + [item]

    def window(arguments):
        return {"local_date": arguments["local_date"], "evidence": arguments["evidence"]}

    pending = evidence_of(standing(dataclasses.replace(marker_nights()[0], record_id=MARKER_RECORD + 3), "pending"))
    spaced = first.outcome.header_bytes.replace(b",", b", ", 1)
    other_record = encoded({**header, "record_id": str(MARKER_RECORD + 5)})
    bad_body = first.outcome.body_bytes.replace(MARKER_TITLE.encode(), MARKER_TITLE.encode() + b"-x")
    cases = [
        # A wrong-type element replaces its record, so its type is the only fault.
        ("non-evidence element", [dataclasses.astuple(first)] + good[1:], INVALID),
        ("duck-typed element", [types.SimpleNamespace(**vars(first))] + good[1:], INVALID),
        ("duck-typed outcome", [dataclasses.replace(first, outcome=types.SimpleNamespace(**vars(first.outcome)))]
         + good[1:], INVALID),
        ("bool record_id", [dataclasses.replace(first, record_id=True)] + good[1:], INVALID),
        ("empty origin", [dataclasses.replace(first, origin="")] + good[1:], INVALID),
        ("bytes on a quarantine", [first, dataclasses.replace(second, outcome=dataclasses.replace(
            second.outcome, header_bytes=first.outcome.header_bytes, body_bytes=first.outcome.body_bytes))] + good[2:],
         INVALID),
        ("last revision not a revision", [first, dataclasses.replace(second, last_revision=second.outcome)] + good[2:],
         INVALID),
        ("header not canonical", [dataclasses.replace(first, outcome=dataclasses.replace(
            first.outcome, header_bytes=spaced), last_revision=dataclasses.replace(
            first.outcome, header_bytes=spaced))] + good[1:], INVALID),
        ("another record identity", [dataclasses.replace(first, outcome=dataclasses.replace(
            first.outcome, header_bytes=other_record), last_revision=dataclasses.replace(
            first.outcome, header_bytes=other_record))] + good[1:], INVALID),
        ("body digest", [dataclasses.replace(first, outcome=dataclasses.replace(first.outcome, body_bytes=bad_body),
                                             last_revision=dataclasses.replace(first.outcome, body_bytes=bad_body))]
         + good[1:], INVALID),
        ("repeated record", with_(dataclasses.replace(second)), INVALID),
        ("other processor version", [dataclasses.replace(first, outcome=dataclasses.replace(
            first.outcome, processor_version="interpret-sleep-session@2"))] + good[1:], INVALID),
        ("pending record", with_(pending), PENDING),
    ]
    out = []
    for name, evidence, failure in cases:
        arguments = marker_arguments(evidence=evidence)
        out.append((name, "derive", arguments, failure))
        if failure == INVALID and name not in ("other processor version",):
            out.append((name + " (window)", "window", window(arguments), failure))
    out += [
        ("overlapping policies", "derive", marker_arguments(policies=[
            policy(MARKER_RECORD + 3, MARKER_ORIGIN, first=MARKER_DAY, last=MARKER_DAY),
            policy(MARKER_RECORD + 4, MARKER_ORIGIN, first=MARKER_DAY - ONE, last=MARKER_DAY)]), INVALID),
        ("policy origins as a list", "derive", marker_arguments(policies=[
            SelectionPolicy(MARKER_RECORD + 3, [(HC, MARKER_ORIGIN)], MARKER_DAY, MARKER_DAY)]), INVALID),
        ("datetime local date", "derive", marker_arguments(local_date=datetime(2026, 3, 14, 6)), INVALID),
        ("datetime local date (window)", "window", window(marker_arguments(local_date=datetime(2026, 3, 14, 6))),
         INVALID),
        ("bare evidence", "derive", marker_arguments(evidence=first), INVALID),
        ("bare evidence (window)", "window", window(marker_arguments(evidence=first)), INVALID),
        ("no positions", "derive", marker_arguments(positions=[]), INVALID),
        ("naive position", "derive", marker_arguments(positions=[summary_contract.DeliveryPosition(
            "installation-marker", 3, datetime(2026, 3, 14, 7), datetime(2026, 3, 14, 7, 1))]), INVALID),
        ("unsupported processor", "derive", marker_arguments(processor_version="interpret-sleep-session@2"),
         UNSUPPORTED),
    ]
    return out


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


def input_objects(arguments: dict) -> set[int]:
    """Identities of the arguments, their elements, and the elements' identities, bytes, origins, and dates.

    The processor version and the kind and policy-identity texts are vocabulary, not input data, so they are left
    out; equal module literals may be the same object."""
    objects: list = []

    def add(*values):
        for value in values:
            if value is None or isinstance(value, bool) or (type(value) is int and abs(value) <= 256):
                continue
            objects.append(value)

    def outcome(value):
        if isinstance(value, SleepOutcome):
            add(value, value.outcome_id, value.header_bytes, value.body_bytes)

    for name, argument in arguments.items():
        if name == "processor_version":
            continue
        add(argument)
        elements = list(argument) if isinstance(argument, (list, tuple)) else [argument]
        for element in elements:
            add(element)
            if isinstance(element, SleepEvidence):
                add(element.record_id, element.selection_id, element.source_system_kind, element.origin)
                outcome(element.outcome)
                outcome(element.last_revision)
            elif isinstance(element, SelectionPolicy):
                add(element.policy_id, element.origins, element.first_date, element.last_date)
                for pair in element.origins:
                    add(pair, *pair)
            elif isinstance(element, summary_contract.DeliveryPosition):
                add(element.installation_id, element.sequence, element.receipt_time, element.processed_at)
            elif isinstance(element, tuple) or hasattr(element, "__dict__"):
                for value in (element if isinstance(element, tuple) else vars(element).values()):
                    if isinstance(value, (bytes, SleepOutcome)) or (isinstance(value, str) and not value.isidentifier()
                                                                    and "@" not in value):
                        add(value)
                    outcome(value)
    return {id(item) for item in objects}


# ---- Checks ----

FROM_NIGHTS = object()


class Checks(unittest.TestCase):
    maxDiff = None

    def derive(self, local_date, nights=(), policies=(), positions=POSITIONS, *, evidence=FROM_NIGHTS,
               version=VERSION):
        given = [evidence_of(item) for item in nights] if evidence is FROM_NIGHTS else evidence
        return derive_sleep_summary(local_date=local_date, processor_version=version, evidence=given,
                                    policies=policies, positions=positions)

    def derived(self, local_date, nights=(), policies=(), positions=POSITIONS, *, evidence=FROM_NIGHTS,
                given_policies=None, given_positions=None):
        """Derive, compare the header, manifest, and body bytes with the model's, and return the summary."""
        nights, policies, positions = list(nights), list(policies), list(positions)
        expected = model(local_date, nights, policies, positions)
        self.assertIsNone(expected.failure, "fixture: the model refuses this input")
        summary = self.derive(local_date, nights, policies if given_policies is None else given_policies,
                              positions if given_positions is None else given_positions, evidence=evidence)
        self.assert_matches(summary, expected)
        return summary

    def assert_matches(self, summary, expected: Expected) -> None:
        self.assertIs(type(summary), summary_contract.HealthSummary)
        if summary.evidence_bytes != expected.evidence_bytes:
            self.assertEqual(json.loads(summary.evidence_bytes), json.loads(expected.evidence_bytes))
        if summary.body_bytes != expected.body_bytes:
            self.assertEqual(body_of(summary), expected.body)
            self.assertEqual(summary.body_bytes, expected.body_bytes)
        if summary.header_bytes != expected.header_bytes:
            self.assertEqual(json.loads(summary.header_bytes), json.loads(expected.header_bytes))
            self.assertEqual(summary.header_bytes, expected.header_bytes)
        self.assertEqual(summary.summary_sha256, sha(expected.header_bytes))
        self.assertEqual(summary.header.body_sha256, None if expected.body_bytes is None else sha(expected.body_bytes))
        self.assertEqual(summary.header.watermark.evidence_set_sha256, sha(expected.evidence_bytes))

    def refused(self, failure: str, local_date=DAY, nights=(), policies=(), positions=POSITIONS, *,
                evidence=FROM_NIGHTS, version=VERSION) -> None:
        with self.assertRaises(SleepSummaryFailure) as caught:
            self.derive(local_date, nights, policies, positions, evidence=evidence, version=version)
        self.assertIs(type(caught.exception), SleepSummaryFailure)
        self.assertEqual(caught.exception.args, (failure,))
        self.assertEqual(caught.exception.failure, failure)

    def window_refused(self, local_date, evidence) -> None:
        with self.assertRaises(SleepSummaryFailure) as caught:
            evidence_window(local_date=local_date, evidence=evidence)
        self.assertEqual(caught.exception.args, (INVALID,))

    def window(self, local_date, nights=(), *, evidence=FROM_NIGHTS) -> tuple[date, date]:
        given = [evidence_of(item) for item in nights] if evidence is FROM_NIGHTS else evidence
        result = evidence_window(local_date=local_date, evidence=given)
        self.assertIs(type(result), tuple)
        self.assertEqual([type(item) for item in result], [date, date])
        self.assertEqual(result, window_model(local_date, nights))
        return result

    def assert_marker_free(self, text: str) -> None:
        for marker in marker_texts():
            self.assertNotIn(marker, text)


# ---- R1 ----

class R1GovernedScopeContract(unittest.TestCase):
    def test_contract_shape_and_dependencies(self) -> None:
        self.assertEqual((CONTRACT["contract_schema"], CONTRACT["scope"], CONTRACT["version"], CONTRACT["kind"]),
                         (1, "derive-sleep-summary", "1", "leaf"))
        self.assertEqual(CONTRACT["dependencies"], [{"scope": "summary-contract", "version": "1"},
                                                    {"scope": "interpret-sleep-session", "version": "1"}])
        self.assertEqual([(item["name"], item["outcome"]) for item in CONTRACT["named_failures"]], [
            ("sleep-summary-input-invalid", "invariant-refusal"),
            ("sleep-summary-processor-unsupported", "refusal"),
            ("sleep-summary-evidence-pending", "retryable"),
            ("sleep-summary-invariant-violated", "invariant-refusal"),
        ])
        self.assertEqual([item["name"] for item in CONTRACT["inputs"]],
                         ["local_date", "processor_version", "sleep_evidence", "source_selection_policies",
                          "watermark_positions"])
        self.assertEqual({item["mode"] for item in CONTRACT["inputs"]}, {"pure"})
        self.assertEqual(CONTRACT["observable_effects"], [])
        oracle = CONTRACT["acceptance_oracle"]
        self.assertEqual(oracle["specification"], "packs/derive-sleep-summary-1.spec.md")
        self.assertEqual(oracle["executable_tests"], {"python": "tests/acceptance/test_derive_sleep_summary_1.py"})
        self.assertEqual(oracle["runner"], "tests/acceptance/run_derive_sleep_summary_1.sh")
        self.assertEqual(oracle["languages"], ["python"])

    def test_effects_declaration_is_empty(self) -> None:
        self.assertEqual(EFFECTS, {"effects_format": 1, "effects": []})

    def test_scope_map_row_does_not_contradict_contract(self) -> None:
        row = next(line for line in SCOPE_MAP.splitlines() if line.startswith("| `derive-sleep-summary` |"))
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        self.assertEqual(cells[1], "leaf")
        self.assertEqual(set(re.findall(r"`([a-z0-9-]+)`", cells[-1])),
                         {item["scope"] for item in CONTRACT["dependencies"]})
        self.assertIn("wake date", cells[2])
        # Decision 9: cross-session overlaps are unioned only on one wake date.
        for text in ("same-wake-date cross-session overlaps unioned", "overlaps across wake dates unresolved",
                     "gaps unclassified", "differently classified overlap unresolved", "time never double-counted"):
            self.assertIn(text, cells[4])


# ---- R2 ----

class R2PureDeterministicOrderIndependent(Checks):
    def test_result_ignores_input_order(self) -> None:
        nights = [night(1), night(10, shift=20 * MIN), standing(night(3), "quarantined"),
                  standing(night(9), "in-conflict"), simple(2, at(DAY, 7), at(DAY, 8), (at(DAY, 7), at(DAY, 8), 0))]
        evidence = [evidence_of(item) for item in nights]
        first = self.derived(DAY, nights)
        for order in itertools.permutations(evidence):
            self.assertEqual(self.derive(DAY, evidence=list(order)).header_bytes, first.header_bytes)
            self.assertEqual(self.derive(DAY, evidence=order).body_bytes, first.body_bytes)
        policies = [policy(3, ORIGIN_A, last=DAY - ONE), policy(1, ORIGIN_A, ORIGIN_B, first=DAY, last=DAY),
                    policy(2, ORIGIN_B, first=DAY + ONE)]
        with_policies = self.derived(DAY, nights, policies)
        for order in itertools.permutations(policies):
            self.assertEqual(self.derive(DAY, nights, list(order)).header_bytes, with_policies.header_bytes)
        for seed in range(6):
            items = generated_nights(300 + seed)
            policies = generated_policies(300 + seed)
            evidence = [evidence_of(item) for item in items]
            expected = model(DAY, items, policies)
            if expected.failure is not None:
                continue
            rng = random.Random(seed)
            for _ in range(6):
                shuffled = list(evidence)
                rng.shuffle(shuffled)
                self.assert_matches(self.derive(DAY, policies=list(reversed(policies)), evidence=shuffled), expected)
            keyed = {item: f"metadata-{k}" for k, item in enumerate(evidence)}
            for given in (tuple(evidence), iter(evidence), (item for item in evidence), frozenset(evidence), keyed):
                self.assert_matches(self.derive(DAY, policies=iter(policies), evidence=given), expected)

    def test_same_input_gives_identical_bytes(self) -> None:
        nights = [night(1), night(2, shift=45 * MIN), standing(night(3), "policy-pending")]
        evidence = [evidence_of(item) for item in nights]
        first = self.derived(DAY, nights)
        # Equal copies, down to fresh bytes and a fresh version string, give the same bytes.
        copies = [dataclasses.replace(item, last_revision=dataclasses.replace(
            item.last_revision, header_bytes=bytes(bytearray(item.last_revision.header_bytes)),
            body_bytes=bytes(bytearray(item.last_revision.body_bytes))), outcome=None if item.outcome is None else
            dataclasses.replace(item.outcome, header_bytes=None if item.outcome.header_bytes is None else
                                bytes(bytearray(item.outcome.header_bytes)))) for item in evidence]
        version = "".join(["interpret-sleep-session", "@", "1"])
        again = derive_sleep_summary(local_date=date(2026, 1, 16), processor_version=version, evidence=copies,
                                     policies=[], positions=list(POSITIONS))
        self.assertEqual((again.header_bytes, again.evidence_bytes, again.body_bytes, again.summary_sha256),
                         (first.header_bytes, first.evidence_bytes, first.body_bytes, first.summary_sha256))
        self.assertEqual(again, first)
        # Other calls and failures in between share no state with later calls.
        self.derived(DAY, [night(1, origin=ORIGIN_B), night(2)])
        self.refused(PENDING, DAY, [standing(night(4), "pending")])
        self.refused(INVALID, DAY, evidence=evidence + [evidence[0]])
        self.derived(DAY + ONE, nights)
        self.assertEqual(self.derive(DAY, evidence=evidence), first)
        stdout, _ = run_python("import test_derive_sleep_summary_1 as t; print(t.scenario_text())", {})
        self.assertEqual(stdout.strip().splitlines()[-1], scenario_text())

    def test_result_ignores_host_timezone_locale_and_hash_seed(self) -> None:
        expected = scenario_text()
        code = "import test_derive_sleep_summary_1 as t; print(t.scenario_text())"
        for settings in (
            {"TZ": "America/Los_Angeles", "LC_ALL": "C", "LANG": "C", "PYTHONHASHSEED": "1"},
            {"TZ": "Asia/Kolkata", "LC_ALL": "en_US.UTF-8", "LANG": "en_US.UTF-8", "PYTHONHASHSEED": "2"},
            {"TZ": "Pacific/Chatham", "LC_ALL": "de_DE.UTF-8", "LANG": "de_DE.UTF-8", "PYTHONHASHSEED": "3"},
        ):
            with self.subTest(**settings):
                stdout, _ = run_python(code, settings)
                self.assertEqual(stdout.strip().splitlines()[-1], expected)

    def test_derivation_reads_no_clock_or_io(self) -> None:
        scenario_text()
        code = r"""
import json, os, sys, time, logging, zoneinfo
# Modules an implementation commonly needs are imported first, and the published modules this unit uses.
import hashlib, re, decimal, fractions, dataclasses, typing, collections, functools, itertools, math, unicodedata
import copy, enum, struct, base64, datetime, string, operator, bisect, heapq, io, traceback, types, inspect
import contextlib, pathlib, sqlite3, shutil, importlib.resources, collections.abc, numbers, codecs, unittest
import locale, calendar, _strptime, json.decoder, json.encoder, binascii, textwrap, weakref, array, ipaddress
import random, signal, subprocess, statistics
import activity_tracker_portal.summary_contract
import activity_tracker_portal.interpret_sleep_session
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
import activity_tracker_portal.derive_sleep_summary as module
import test_derive_sleep_summary_1 as t
# The scenario's revisions are built by the published processor before the calls are watched.
cases = t.scenario_cases()
# Both the text mapping and, where the platform has one, the bytes mapping are guarded, so os.getenv and
# os.getenvb are covered too.
original = os.environ
os.environ = Environ(original)
original_bytes = os.environb if os.supports_bytes_environ else None
if original_bytes is not None:
    os.environb = Environ(original_bytes)
phase[0] = "calls"
first = t.scenario_text(cases)
second = t.scenario_text(cases)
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
        self.assertEqual(json.loads(stdout), {"events": [], "clock": [], "environment": [], "logs": [], "same": True})

    def test_input_is_not_mutated(self) -> None:
        nights = [night(1), night(2, shift=MIN), standing(night(3), "failed"), night(4, DAY - ONE)]
        evidence = [evidence_of(item) for item in nights]
        policies = [policy(1, ORIGIN_A, first=DAY - ONE, last=DAY + ONE)]
        positions = list(POSITIONS)
        snapshot = (list(evidence), [repr(dataclasses.astuple(item)) for item in evidence], list(policies),
                    repr([dataclasses.astuple(item) for item in policies]), list(positions),
                    repr([dataclasses.astuple(item) for item in positions]))
        summary = self.derived(DAY, nights, policies, positions, evidence=evidence)
        evidence_window(local_date=DAY, evidence=evidence)
        self.assertEqual((evidence, [repr(dataclasses.astuple(item)) for item in evidence], policies,
                          repr([dataclasses.astuple(item) for item in policies]), positions,
                          repr([dataclasses.astuple(item) for item in positions])), snapshot)
        self.assertTrue(all(a is b for a, b in zip(evidence, snapshot[0])))
        # The summary holds none of the input's bytes objects.
        inputs = {id(item.last_revision.body_bytes) for item in evidence}
        self.assertNotIn(id(summary.body_bytes), inputs)
        frozen = tuple(evidence)
        self.derive(DAY, evidence=frozen, policies=tuple(policies), positions=tuple(positions))
        self.assertEqual(frozen, tuple(evidence_of(item) for item in nights))

    def test_values_are_frozen(self) -> None:
        outcome = SleepOutcome(5, "quarantine", VERSION, "none", None, None)
        revision = SleepOutcome(6, "revision", VERSION, "none", b"{}", b"{}")
        values = (
            outcome,
            SleepEvidence(1, HC, ORIGIN_A, 2, "projection", outcome, False, revision),
            SelectionPolicy(3, ((HC, ORIGIN_A),), DAY, None),
        )
        expected_fields = {
            SleepOutcome: ["outcome_id", "kind", "processor_version", "policy_identity", "header_bytes", "body_bytes"],
            SleepEvidence: ["record_id", "source_system_kind", "origin", "selection_id", "selection_kind", "outcome",
                            "job_failed", "last_revision"],
            SelectionPolicy: ["policy_id", "origins", "first_date", "last_date"],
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
        self.assertTrue(issubclass(SleepSummaryFailure, Exception))
        for name in FAILURES:
            failure = SleepSummaryFailure(name)
            self.assertEqual((failure.args, failure.failure), ((name,), name))


# ---- R3 ----

class R3Constants(unittest.TestCase):
    def test_constants_are_exact(self) -> None:
        self.assertEqual(DERIVATION_VERSION, "derive-sleep-summary@1")
        self.assertEqual((MEASURE, RECORD_TYPE), ("sleep-summary", "sleep-session"))
        self.assertIn(RECORD_TYPE, summary_contract.MEASURES[MEASURE])
        self.assertEqual(SUPPORTED_PROCESSOR_VERSIONS, ("interpret-sleep-session@1",))
        self.assertEqual(ASLEEP_CODES, (2, 4, 5, 6))
        self.assertEqual(AWAKE_CODES, (1, 3, 7))
        self.assertEqual(UNCLASSIFIED_CODES, (0,))
        self.assertEqual(WINDOW_DAYS, 2)
        self.assertEqual(FAILURES, ("sleep-summary-input-invalid", "sleep-summary-processor-unsupported",
                                    "sleep-summary-evidence-pending", "sleep-summary-invariant-violated"))
        for value in (DERIVATION_VERSION, MEASURE, RECORD_TYPE):
            self.assertIs(type(value), str)
        for value in (SUPPORTED_PROCESSOR_VERSIONS, ASLEEP_CODES, AWAKE_CODES, UNCLASSIFIED_CODES, FAILURES):
            self.assertIs(type(value), tuple)
        for value in ASLEEP_CODES + AWAKE_CODES + UNCLASSIFIED_CODES + (WINDOW_DAYS,):
            self.assertIs(type(value), int)
        self.assertEqual(PROCESSOR.processor_version, SUPPORTED_PROCESSOR_VERSIONS[0])

    def test_stage_classes_cover_every_declared_code(self) -> None:
        declared = PROJECTION_MODEL["constants"]["sleep-stage"]["values"]
        self.assertEqual(sorted(declared.values()), list(range(8)))
        classes = (set(ASLEEP_CODES), set(AWAKE_CODES), set(UNCLASSIFIED_CODES))
        for left, right in itertools.combinations(classes, 2):
            self.assertFalse(left & right)
        self.assertEqual(set().union(*classes), set(declared.values()))
        self.assertEqual({declared[name] for name in ("STAGE_TYPE_SLEEPING", "STAGE_TYPE_LIGHT", "STAGE_TYPE_DEEP",
                                                       "STAGE_TYPE_REM")}, set(ASLEEP_CODES))
        self.assertEqual({declared[name] for name in ("STAGE_TYPE_AWAKE", "STAGE_TYPE_OUT_OF_BED",
                                                       "STAGE_TYPE_AWAKE_IN_BED")}, set(AWAKE_CODES))
        self.assertEqual(declared["STAGE_TYPE_UNKNOWN"], UNCLASSIFIED_CODES[0])


# ---- R4 ----

def edited_header(outcome: SleepOutcome, **changes) -> bytes:
    header = json.loads(outcome.header_bytes)
    for path, value in changes.items():
        target = header
        keys = path.split("__")
        for key in keys[:-1]:
            target = target[key]
        if value is DELETE:
            del target[keys[-1]]
        else:
            target[keys[-1]] = value
    return encoded(header)


DELETE = object()


def with_bytes(item: SleepEvidence, header: bytes | None = None, body: bytes | None = None,
               which: str = "both") -> SleepEvidence:
    """The record with its placing revision's bytes replaced: the outcome and last revision when they are one."""
    def changed(outcome):
        return dataclasses.replace(outcome, header_bytes=outcome.header_bytes if header is None else header,
                                   body_bytes=outcome.body_bytes if body is None else body)

    last = changed(item.last_revision)
    outcome = item.outcome
    if outcome is not None and outcome.kind == "revision":
        outcome = changed(outcome)
    return dataclasses.replace(item, outcome=outcome, last_revision=last)


def byte_faults(outcome: SleepOutcome) -> dict[str, dict]:
    """Each fault R4 refuses in a revision's bytes, built from this revision's own bytes. Faults in the body come
    with a header whose digest matches the changed body, so the digest check cannot mask them."""
    header, body = outcome.header_bytes, outcome.body_bytes
    record = json.loads(header)["record_id"]
    spaced_body = body.replace(b":", b": ", 1)
    return {
        "space in header": dict(header=header.replace(b",", b", ", 1)),
        "keys reordered": dict(header=json.dumps(dict(reversed(list(json.loads(header).items()))),
                                                 ensure_ascii=False, separators=(",", ":")).encode()),
        "escaped character": dict(header=header.replace(b'"sleep-session"', b'"sleep\\u002dsession"', 1)),
        "trailing newline": dict(header=header + b"\n"),
        "duplicate key": dict(header=b'{"body_schema":{},' + header[1:]),
        "not UTF-8": dict(header=header.replace(b"sleep-session", b"sleep-sessi\xff", 1)),
        "not JSON": dict(header=b"not json"),
        "a JSON array": dict(header=b"[]"),
        "another record type": dict(header=edited_header(outcome, record_type="heart-rate")),
        "another body record type": dict(header=edited_header(outcome, body_schema__record_type="steps")),
        "another record identity": dict(header=edited_header(outcome, record_id=str(int(record) + 1))),
        "record identity spelled with a zero": dict(header=edited_header(outcome, record_id="0" + record)),
        "an instant": dict(header=edited_header(outcome, time__shape="instant", time__end=DELETE)),
        "no end": dict(header=edited_header(outcome, time__end=DELETE)),
        "body digest": dict(header=edited_header(outcome, body_sha256=sha(b"{}"))),
        "changed body": dict(body=encoded({**json.loads(body), "notes": "synthetic changed notes"})),
        "body version 2": dict(header=edited_header(outcome, body_schema__body_version=2)),
        "body not canonical": dict(header=edited_header(outcome, body_sha256=sha(spaced_body)), body=spaced_body),
        "body not JSON": dict(header=edited_header(outcome, body_sha256=sha(b"not json")), body=b"not json"),
        # Alternate spellings of a number the processor writes as an integer: equal once parsed, not RFC 8785.
        "integer spelled 1.0": dict(header=respelled(header, b'"body_version":1', b'"body_version":1.0')),
        "integer spelled 1e0": dict(header=respelled(header, b'"body_version":1', b'"body_version":1e0')),
        "integer spelled 1E0": dict(header=respelled(header, b'"projection_schema_version":1',
                                                      b'"projection_schema_version":1E0')),
        "integer spelled 2.00": dict(header=respelled(header, b'"recording_method":2', b'"recording_method":2.00')),
        "stage code spelled 4.0": dict(header=edited_header(outcome, body_sha256=sha(respelled_stage(body, b".0"))),
                                       body=respelled_stage(body, b".0")),
        "stage code spelled 4e0": dict(header=edited_header(outcome, body_sha256=sha(respelled_stage(body, b"e0"))),
                                       body=respelled_stage(body, b"e0")),
    }


def respelled(data: bytes, old: bytes, new: bytes) -> bytes:
    assert data.count(old) == 1, old
    changed = data.replace(old, new)
    assert json.loads(changed) == json.loads(data)
    return changed


def respelled_stage(body: bytes, suffix: bytes) -> bytes:
    """The body with its first stage code spelled with `suffix`; the header digest is updated by the caller."""
    changed, count = re.subn(rb'("stage":[0-9]+)', rb"\1" + suffix, body, count=1)
    assert count == 1 and json.loads(changed) == json.loads(body)
    return changed


class R4InputValidation(Checks):
    def base(self) -> tuple[list[Night], list[SleepEvidence]]:
        nights = [night(1), standing(night(2, shift=MIN), "quarantined"), standing(night(3), "in-conflict")]
        return nights, [evidence_of(item) for item in nights]

    def refused_everywhere(self, evidence: list, window: bool = True) -> None:
        self.refused(INVALID, evidence=evidence)
        self.refused(INVALID, evidence=list(reversed(evidence)))
        if window:
            self.window_refused(DAY, evidence)
            self.window_refused(DAY, list(reversed(evidence)))

    def test_each_field_domain_is_checked(self) -> None:
        nights, good = self.base()
        self.derived(DAY, nights)
        first, second = good[0], good[1]
        revision, quarantine = first.outcome, second.outcome
        stale = with_stale_last_revision(nights[0])
        evidence_bad = {
            "record_id": (0, -1, True, False, 1.0, "1", None),
            "selection_id": (0, -2, True, 1.5, "50001", None),
            "source_system_kind": ("", None, HC.encode(), (HC,)),
            "origin": ("", None, ORIGIN_A.encode(), 7),
            "selection_kind": ("Projection", "conflicted", "", None, True),
            "outcome": ("revision", second, (revision,), dataclasses.astuple(revision),
                        types.SimpleNamespace(**vars(revision))),
            "job_failed": (0, 1, None, "False"),
            "last_revision": (None, "revision", (revision,), quarantine, types.SimpleNamespace(**vars(revision))),
        }
        for name, values in evidence_bad.items():
            for value in values:
                with self.subTest(field=name, value=repr(value)[:60]):
                    self.refused_everywhere([dataclasses.replace(first, **{name: value})] + good[1:])
        outcome_bad = {
            "outcome_id": (0, -1, True, 1.0, "90001", None),
            "kind": ("Revision", "canonical-revision", "", None, "unknown"),
            "processor_version": ("", None, VERSION.encode()),
            "policy_identity": ("", None, b"none", 0),
            "header_bytes": (None, revision.header_bytes.decode(), bytearray(revision.header_bytes)),
            "body_bytes": (None, revision.body_bytes.decode(), bytearray(revision.body_bytes)),
        }
        for name, values in outcome_bad.items():
            for value in values:
                with self.subTest(outcome=name, value=repr(value)[:60]):
                    changed = dataclasses.replace(revision, **{name: value})
                    self.refused_everywhere([dataclasses.replace(first, outcome=changed, last_revision=changed)]
                                            + good[1:])
                    # The same faults in a last revision that places a record, and in one that does not.
                    last = dataclasses.replace(second.last_revision, **{name: value})
                    self.refused_everywhere([first, dataclasses.replace(second, last_revision=last), good[2]])
                    self.refused_everywhere([dataclasses.replace(stale, last_revision=dataclasses.replace(
                        stale.last_revision, **{name: value}))] + good[1:])
        for name, value in (("outcome_id", 0), ("kind", "Quarantine"), ("processor_version", ""),
                            ("policy_identity", None), ("header_bytes", revision.header_bytes),
                            ("body_bytes", revision.body_bytes), ("header_bytes", b"")):
            with self.subTest(non_revision=name):
                # A Quarantine carries no bytes.
                changed = dataclasses.replace(quarantine, **{name: value})
                self.refused_everywhere([first, dataclasses.replace(second, outcome=changed), good[2]])
        valid = [policy(1, ORIGIN_A, first=DAY - ONE, last=DAY + ONE)]
        self.derived(DAY, nights, valid)
        policy_bad = {
            "policy_id": (0, -1, True, "1", None, 1.0),
            "origins": ((), [(HC, ORIGIN_A)], ((HC,),), ((HC, ORIGIN_A, "x"),), ((HC, ORIGIN_A), (HC, ORIGIN_A)),
                        (("", ORIGIN_A),), ((HC, ""),), ((HC, None),), ((HC, ORIGIN_A.encode()),), HC, None,
                        ([HC, ORIGIN_A],)),
            "first_date": (datetime(2026, 1, 15), datetime(2026, 1, 15, tzinfo=UTC), "2026-01-15", 20260115),
            "last_date": (datetime(2026, 1, 17), "2026-01-17", 20260117),
        }
        for name, values in policy_bad.items():
            for value in values:
                with self.subTest(policy=name, value=repr(value)[:60]):
                    self.refused(INVALID, DAY, nights, [dataclasses.replace(valid[0], **{name: value})])
        with self.subTest(policy="first date after last date"):
            # A policy whose first date follows its last (settles).
            self.refused(INVALID, DAY, nights, [policy(1, ORIGIN_A, first=DAY + ONE, last=DAY)])
        for value in (datetime(2026, 1, 16), datetime(2026, 1, 16, tzinfo=UTC), "2026-01-16", None, 20260116,
                      DAY.toordinal()):
            with self.subTest(local_date=repr(value)):
                self.refused(INVALID, value, nights)
                self.window_refused(value, good)
        # The edges of each domain are accepted.
        big = [night(2**64 + 1, ids=(2**63, 2**70, 0)), standing(night(2**53 + 1, ids=(2**60, 2**61, 2**62)),
                                                                   "quarantined")]
        self.derived(DAY, big)
        self.derived(DAY, [night(1, origin="org.synthetic.é")], [policy(2**70, "org.synthetic.é")])
        self.derived(DAY, nights, [policy(1, ORIGIN_A, first=DAY, last=DAY)])

    def test_repeated_record_is_refused(self) -> None:
        nights, good = self.base()
        first = good[0]
        for other in (first, dataclasses.replace(first), dataclasses.replace(good[1], record_id=1),
                      evidence_of(night(1, DAY - ONE)), dataclasses.replace(first, selection_id=7)):
            with self.subTest(other=repr(other)[:80]):
                self.refused_everywhere(good + [other])
        many = [evidence_of(item) for item in generated_nights(5)]
        self.refused(INVALID, evidence=many + [dataclasses.replace(many[len(many) // 2])])
        # One record on different dates, in separate calls, is fine.
        self.derived(DAY - ONE, [night(1, DAY - ONE)])
        self.derived(DAY, [night(1)])

    def test_revision_bytes_are_checked(self) -> None:
        nights, good = self.base()
        first, second = good[0], good[1]
        # Record 1 with a separate, valid, earlier last revision: accepted, and placed by its outcome (R6).
        stale = with_stale_last_revision(nights[0])
        self.derived(DAY, nights, evidence=[stale] + good[1:])
        self.window(DAY, nights, evidence=[stale] + good[1:])
        placements = {
            # The outcome is the revision that places the record, and is also its last revision.
            "placing outcome": (first.outcome, lambda changed: [dataclasses.replace(
                first, outcome=changed, last_revision=changed)] + good[1:]),
            # A quarantined record is placed by its last revision.
            "placing last revision": (second.last_revision, lambda changed: [
                first, dataclasses.replace(second, last_revision=changed), good[2]]),
            # Every supplied revision is read, including a last revision that places nothing (settles).
            "non-placing last revision": (stale.last_revision, lambda changed: [
                dataclasses.replace(stale, last_revision=changed)] + good[1:]),
        }
        for placement, (source, evidence) in placements.items():
            for name, change in byte_faults(source).items():
                with self.subTest(name, revision=placement):
                    self.refused_everywhere(evidence(dataclasses.replace(
                        source, header_bytes=change.get("header", source.header_bytes),
                        body_bytes=change.get("body", source.body_bytes))))
        # The published positive vectors themselves read as revisions.
        for vector_name, vector in SLEEP_VECTORS.items():
            with self.subTest(vector=vector_name):
                data = vector["bytes"].encode("utf-8")
                projection = vector["projection"]
                result = interpret(ProcessingInput(
                    HC, projection["metadata"]["data_origin"]["package_name"], "sleep-session",
                    projection["metadata"]["id"], 4, 5, 6, vector["sha256"], datetime(2026, 1, 15, 9, tzinfo=UTC), 1,
                    data), PROCESSOR, [FallbackTimezonePolicy("synthetic-fallback-utc", None, "UTC")])
                self.assertIs(type(result), CanonicalRevision)
                outcome = SleepOutcome(9, "revision", result.processor_version, result.policy_identity,
                                       result.header_bytes, result.body_bytes)
                item = SleepEvidence(4, HC, projection["metadata"]["data_origin"]["package_name"], 5, "projection",
                                     outcome, False, outcome)
                summary = derive_sleep_summary(local_date=date(2026, 1, 15), processor_version=VERSION,
                                               evidence=[item], policies=[], positions=POSITIONS)
                self.assertEqual(standings_of(summary), {4: "contributing"})
                self.assertEqual(body_of(summary)["totals"]["covered_ns"], str(30 * MIN))
                self.assertEqual(evidence_window(local_date=date(2026, 1, 15), evidence=[item]),
                                 (date(2026, 1, 13), date(2026, 1, 17)))

    def test_processor_version_must_be_supported_and_consistent(self) -> None:
        nights, good = self.base()
        for version in ("interpret-sleep-session@2", "interpret-steps@1", "interpret-sleep-session@1 ",
                        "Interpret-Sleep-Session@1", "interpret-source-projection@1", ""):
            with self.subTest(version=version):
                self.refused(UNSUPPORTED, evidence=[], version=version)
                self.refused(UNSUPPORTED, DAY - ONE, evidence=[], version=version)
                # Evidence under that version, with its own revisions, a pending record, and a conflict, or evidence
                # under another version, is refused as unsupported: the version is decided before the evidence is
                # read (settles).
                self.refused(UNSUPPORTED, evidence=good, version=version)
                if version:
                    under = []
                    for item in good + [evidence_of(standing(night(4), "pending"))]:
                        last = dataclasses.replace(item.last_revision, processor_version=version,
                                                   header_bytes=edited_header(item.last_revision,
                                                                              processor_version=version))
                        outcome = item.outcome
                        if outcome is not None:
                            outcome = last if outcome.kind == "revision" else dataclasses.replace(
                                outcome, processor_version=version)
                        under.append(dataclasses.replace(item, outcome=outcome, last_revision=last))
                    self.refused(UNSUPPORTED, evidence=under, version=version)
        other = "interpret-sleep-session@2"
        first, second, third = good
        cases = {
            "revision outcome": [dataclasses.replace(first, outcome=dataclasses.replace(
                first.outcome, processor_version=other), last_revision=dataclasses.replace(
                first.last_revision, processor_version=other)), second, third],
            "outcome only": [dataclasses.replace(first, outcome=dataclasses.replace(
                first.outcome, processor_version=other)), second, third],
            "quarantine": [first, dataclasses.replace(second, outcome=dataclasses.replace(
                second.outcome, processor_version=other)), third],
            "last revision": [first, dataclasses.replace(second, last_revision=dataclasses.replace(
                second.last_revision, processor_version=other)), third],
            "conflict's last revision": [first, second, dataclasses.replace(third, last_revision=dataclasses.replace(
                third.last_revision, processor_version=other))],
            "another date": [first, second, third, dataclasses.replace(
                evidence_of(night(9, DAY - timedelta(days=5))), outcome=None, job_failed=True,
                last_revision=dataclasses.replace(evidence_of(night(9, DAY - timedelta(days=5))).last_revision,
                                                  processor_version=other))],
        }
        for name, evidence in cases.items():
            with self.subTest(consistency=name):
                self.refused(INVALID, evidence=evidence)
        self.derived(DAY, nights)

    def test_overlapping_live_policies_are_refused(self) -> None:
        nights, _ = self.base()
        sharing = (
            (policy(1, ORIGIN_A), policy(2, ORIGIN_A, first=DAY, last=DAY)),
            (policy(1, ORIGIN_A, first=DAY - 3 * ONE, last=DAY), policy(2, ORIGIN_B, first=DAY, last=DAY + 3 * ONE)),
            (policy(1, ORIGIN_A, last=DAY), policy(2, ORIGIN_B, first=DAY)),
            (policy(1, ORIGIN_A, first=DAY, last=DAY), policy(1, ORIGIN_A, first=DAY, last=DAY)),
            (policy(1, ORIGIN_A, first=DAY + 30 * ONE, last=DAY + 40 * ONE), policy(2, ORIGIN_A, first=DAY + 40 * ONE)),
            (policy(1, ORIGIN_A, last=DAY - 9 * ONE), policy(2, ORIGIN_B, last=DAY - 20 * ONE)),
        )
        for pair in sharing:
            with self.subTest(pair=[p.policy_id for p in pair]):
                self.refused(INVALID, DAY, nights, list(pair))
                self.refused(INVALID, DAY, nights, list(reversed(pair)))
        # Adjacent and distant policies share no day.
        self.derived(DAY, nights, [policy(1, ORIGIN_A, first=DAY - 3 * ONE, last=DAY - ONE),
                                   policy(2, ORIGIN_A, ORIGIN_B, first=DAY, last=DAY + 3 * ONE),
                                   policy(3, ORIGIN_B, first=DAY + 4 * ONE)])
        self.derived(DAY, nights, [policy(1, ORIGIN_A, last=DAY - 10 * ONE), policy(2, ORIGIN_B, first=DAY + 10 * ONE)])

    def test_non_evidence_is_refused(self) -> None:
        nights, good = self.base()
        # Each wrong-type element replaces a record, alone or among the others, so its type is the only fault.
        # The same fields in a real SleepEvidence are accepted.
        self.derived(DAY, nights, evidence=[SleepEvidence(**vars(good[0]))] + good[1:])
        self.window(DAY, nights, evidence=[SleepEvidence(**vars(good[0]))] + good[1:])
        elements = (dataclasses.astuple(good[0]), types.SimpleNamespace(**vars(good[0])),
                    collections.namedtuple("Evidence", list(vars(good[0])))(**vars(good[0])), vars(good[0]),
                    good[0].outcome, policy(1, ORIGIN_A), POSITIONS[0], None, 41, "evidence", [good[0]])
        for element in elements:
            with self.subTest(evidence_element=type(element).__name__):
                self.refused_everywhere([element] + good[1:])
                self.refused_everywhere([element])
        valid = policy(1, ORIGIN_A, first=DAY - ONE, last=DAY + ONE)
        self.derived(DAY, nights, [SelectionPolicy(**vars(valid))])
        for element in (good[0], dataclasses.astuple(valid), types.SimpleNamespace(**vars(valid)), None, 1, "policy",
                        (1, ((HC, ORIGIN_A),))):
            with self.subTest(policy_element=type(element).__name__):
                self.refused(INVALID, DAY, nights, [element])
                self.refused(INVALID, DAY, nights, [policy(1, ORIGIN_A, last=DAY - ONE), element])
        for element in (good[0], dataclasses.astuple(POSITIONS[0]), types.SimpleNamespace(**vars(POSITIONS[1])),
                        None, "position"):
            with self.subTest(position_element=type(element).__name__):
                self.refused(INVALID, DAY, nights, positions=[POSITIONS[0], element])
                self.refused(INVALID, DAY, nights, positions=[element])
        # A bare value where an iterable is expected (settles for each argument).
        for value in (None, 41, good[0], b"evidence"):
            with self.subTest(evidence=type(value).__name__):
                self.refused(INVALID, evidence=value)
                self.window_refused(DAY, value)
        for value in (None, 41, policy(1, ORIGIN_A)):
            with self.subTest(policies=type(value).__name__):
                self.refused(INVALID, DAY, nights, value)
        for value in (None, 41, POSITIONS[0]):
            with self.subTest(positions=type(value).__name__):
                self.refused(INVALID, DAY, nights, positions=value)

    def test_refused_positions_are_input_invalid(self) -> None:
        nights, good = self.base()
        receipt = datetime(2026, 1, 16, 7, tzinfo=UTC)
        position = summary_contract.DeliveryPosition
        refused = {
            "none": [],
            "repeated installation": [position("installation-a", 1, receipt, receipt),
                                      position("installation-a", 2, receipt, receipt)],
            "sequence zero": [position("installation-a", 0, receipt, receipt)],
            "bool sequence": [position("installation-a", True, receipt, receipt)],
            "empty installation": [position("", 1, receipt, receipt)],
            "naive receipt": [position("installation-a", 1, datetime(2026, 1, 16, 7), receipt)],
            "processed before receipt": [position("installation-a", 1, receipt, receipt - timedelta(microseconds=1))],
        }
        for name, positions in refused.items():
            with self.subTest(name):
                self.refused(INVALID, DAY, nights, positions=positions)
                self.refused(INVALID, DAY, [], positions=positions)
                self.refused(INVALID, DAY, nights, positions=iter(positions))
        # A refusal of the positions is input-invalid even with a pending record or an unsettled policy day
        # (settles: every input fault precedes the retryable failure).
        self.refused(INVALID, DAY, nights + [standing(night(4), "pending")], positions=[])
        self.refused(INVALID, DAY, nights + [standing(night(4), "pending")], evidence=good + [good[0]])
        one = [position("installation-z", 2**70, receipt, receipt)]
        self.derived(DAY, nights, positions=one)
        self.derived(DAY, [], positions=one)


# ---- R5 ----

class R5EvidenceWindow(Checks):
    def test_evidence_window_covers_two_dates_around_the_days_sessions(self) -> None:
        self.assertEqual(self.window(DAY), (DAY - 2 * ONE, DAY + 2 * ONE))
        self.assertEqual(self.window(DAY, [simple(1, at(DAY, 1), at(DAY, 7))]), (DAY - 2 * ONE, DAY + 2 * ONE))
        self.assertEqual(self.window(DAY, [night(1)]), (DAY - 3 * ONE, DAY + 2 * ONE))
        long = simple(2, at(DAY - 5 * ONE, 12), at(DAY, 6), (at(DAY - 5 * ONE, 12), at(DAY - 4 * ONE), 4))
        self.assertEqual(self.window(DAY, [night(1), long]), (DAY - 7 * ONE, DAY + 2 * ONE))
        # A start local date after the wake date: local_date is the earlier.
        late = simple(3, at(DAY, 11), at(DAY, 13), start_offset=14 * 60, end_offset=-12 * 60)
        self.assertEqual((late.start_date, late.wake), (DAY + ONE, DAY))
        self.assertEqual(self.window(DAY, [late]), (DAY - 2 * ONE, DAY + 2 * ONE))
        # Records placed on other dates do not widen it.
        other = simple(4, at(DAY - 6 * ONE), at(DAY - ONE, 1))
        self.assertEqual(self.window(DAY, [other, night(1)]), (DAY - 3 * ONE, DAY + 2 * ONE))
        self.assertEqual(self.window(DAY - ONE, [other]), (DAY - 8 * ONE, DAY + ONE))
        # Every record placed on the date counts, whatever its standing, and none fails (settles).
        early = simple(5, at(DAY - 4 * ONE, 23), at(DAY, 2))
        for facts in ("quarantined", "in-conflict", "failed", "failed-after-revision", "policy-pending", "unmodeled",
                      "pending"):
            with self.subTest(facts):
                self.assertEqual(self.window(DAY, [night(1), standing(early, facts)]), (DAY - 6 * ONE, DAY + 2 * ONE))
        # The start date of a fallback-attributed session is the policy's local date.
        tokyo = simple(6, at(DAY - ONE, 15, 30), at(DAY, 1), start_offset=None, end_offset=None, zone="Asia/Tokyo")
        self.assertEqual((tokyo.start_date, tokyo.wake), (DAY, DAY))
        self.assertEqual(self.window(DAY, [tokyo]), (DAY - 2 * ONE, DAY + 2 * ONE))
        honolulu = simple(7, at(DAY, 9), at(DAY, 11), start_offset=None, end_offset=None, zone="Pacific/Honolulu")
        self.assertEqual((honolulu.start_date, honolulu.wake), (DAY - ONE, DAY))
        self.assertEqual(self.window(DAY, [honolulu]), (DAY - 3 * ONE, DAY + 2 * ONE))

    def test_evidence_window_is_clamped_at_the_calendar_edges(self) -> None:
        first_day, last_day = date(1, 1, 1), date(9999, 12, 31)
        self.assertEqual(self.window(first_day), (first_day, date(1, 1, 3)))
        self.assertEqual(self.window(last_day), (date(9999, 12, 29), last_day))
        self.assertEqual(self.window(date(1, 1, 2)), (first_day, date(1, 1, 4)))
        self.assertEqual(self.window(date(9999, 12, 30)), (date(9999, 12, 28), last_day))
        early = simple(1, at(first_day, 1), at(date(1, 1, 2), 5), (at(first_day, 1), at(first_day, 3), 4))
        self.assertEqual(self.window(date(1, 1, 2), [early]), (first_day, date(1, 1, 4)))
        self.derived(date(1, 1, 2), [early])
        late = simple(2, at(date(9999, 12, 29), 22), at(last_day, 5), (at(last_day, 1), at(last_day, 3), 1))
        self.assertEqual(self.window(last_day, [late]), (date(9999, 12, 27), last_day))
        self.derived(last_day, [late])
        self.derived(first_day, [])

    def test_evidence_window_is_stable_under_a_wider_read(self) -> None:
        def read(nights, low, high):
            # operational-store@6's summary-evidence read, exactly: a record whose last revision's start local
            # date is on or before the range's last date and whose end local date is on or after its first. A
            # reversed span, whose start date follows its end date, is not normalized.
            return [item for item in nights if item.start_date <= high and item.wake >= low]

        # Starts at 01:00 on DAY + 1 (+14:00) and ends at 01:00 on DAY (-12:00): the store's read of DAY alone
        # misses it, but it cannot widen the window, and the window's read returns it.
        reversed_span = simple(6000, at(DAY, 11), at(DAY, 13), (at(DAY, 11), at(DAY, 13), 5), start_offset=14 * 60,
                               end_offset=-12 * 60)
        self.assertEqual((reversed_span.start_date, reversed_span.wake), (DAY + ONE, DAY))
        self.assertEqual(read([reversed_span], DAY, DAY), [])
        self.assertEqual(self.window(DAY, []), self.window(DAY, [reversed_span]))
        self.assertEqual(read([reversed_span], *self.window(DAY, [])), [reversed_span])
        for seed in range(16):
            nights = generated_nights(900 + seed) + [standing(simple(
                5000, at(DAY - 3 * ONE, 20), at(DAY, 1), (at(DAY - ONE, 22), at(DAY, 1), 4)), "contributing"),
                reversed_span]
            for local_date in GENERATED_DATES:
                with self.subTest(seed=seed, date=local_date.isoformat()):
                    narrow = read(nights, local_date, local_date)
                    window = self.window(local_date, narrow)
                    self.assertEqual(window, window_model(local_date, nights))
                    wide = read(nights, *window)
                    self.assertEqual(self.window(local_date, wide), window)
                    self.assertEqual(self.window(local_date, nights), window)
                    # The window's read is enough: it derives what the whole history derives.
                    expected = model(local_date, nights)
                    self.assertEqual(model(local_date, wide), expected)
                    if expected.failure is None:
                        self.derived(local_date, wide)
                    else:
                        self.refused(expected.failure, local_date, wide)


# ---- R6 ----

class R6WakeDateAttribution(Checks):
    def test_session_belongs_to_its_end_local_date(self) -> None:
        # 20:00Z to 03:00Z the next day: with +05:30 it ends at 08:30 on DAY.
        # 04:00Z to 04:30Z with -05:00 ends at 23:30 the day before, although it ends later than the first.
        east = simple(1, at(DAY, -4), at(DAY, 3), (at(DAY, -4), at(DAY, 3), 4), start_offset=330, end_offset=330)
        west = simple(2, at(DAY, 4), at(DAY, 4, 30), (at(DAY, 4), at(DAY, 4, 30), 4), start_offset=-300,
                      end_offset=-300)
        self.assertEqual((east.wake, west.wake), (DAY, DAY - ONE))
        on_day = self.derived(DAY, [east, west])
        self.assertEqual(standings_of(on_day), {1: "contributing"})
        before = self.derived(DAY - ONE, [east, west])
        self.assertEqual(standings_of(before), {2: "contributing"})
        # The end offset decides even when the start offset differs.
        mixed = simple(3, at(DAY, -4), at(DAY, 3), start_offset=-300, end_offset=330)
        self.assertEqual(standings_of(self.derived(DAY, [mixed])), {3: "contributing"})
        self.assertEqual(self.derived(DAY - ONE, [mixed]).header.primary_state, "missing")

    def test_session_crossing_midnight_is_not_split(self) -> None:
        item = night(1)
        summary = self.derived(DAY, [item])
        totals = body_of(summary)["totals"]
        self.assertEqual(totals["covered_ns"], str(8 * HOUR + 30 * MIN))
        self.assertEqual(body_of(summary)["sessions"][0]["start_time"], text_of(at(DAY, -2)))
        self.assertEqual(totals["stage_ns"]["4"], str(HOUR))
        before = self.derived(DAY - ONE, [item])
        self.assertEqual((before.header.primary_state, before.body_bytes, standings_of(before)), ("missing", None, {}))
        # A session spanning several local midnights still belongs only to its wake date.
        long = simple(2, at(DAY - 2 * ONE, 20), at(DAY, 4), (at(DAY - 2 * ONE, 20), at(DAY, 4), 2))
        self.assertEqual(body_of(self.derived(DAY, [long]))["totals"]["asleep_ns"], str(32 * HOUR))
        for other in (DAY - 2 * ONE, DAY - ONE, DAY + ONE):
            self.assertEqual(self.derived(other, [long]).header.primary_state, "missing")

    def test_inferred_end_date_uses_the_fallback_policy_date(self) -> None:
        # 14:00Z is 03:00 on DAY in Auckland (+13:00 in January); 05:00Z is 21:00 the day before in Los Angeles.
        auckland = simple(1, at(DAY - ONE, 6), at(DAY - ONE, 14), (at(DAY - ONE, 6), at(DAY - ONE, 14), 5),
                          start_offset=None, end_offset=None, zone="Pacific/Auckland")
        angeles = simple(2, at(DAY, -3), at(DAY, 5), (at(DAY, -3), at(DAY, 5), 6), start_offset=None, end_offset=None,
                         zone="America/Los_Angeles")
        self.assertEqual((auckland.wake, angeles.wake), (DAY, DAY - ONE))
        self.assertEqual(standings_of(self.derived(DAY, [auckland, angeles])), {1: "contributing"})
        self.assertEqual(standings_of(self.derived(DAY - ONE, [auckland, angeles])), {2: "contributing"})
        self.assertEqual(self.derived(DAY - 2 * ONE, [auckland, angeles]).header.primary_state, "missing")

    def test_inferred_attribution_follows_the_revision_policy_identity(self) -> None:
        # The start was inferred and the end experienced: the wake date is not inferred, but the flag is (Decision 1).
        start_inferred = simple(1, at(DAY, -3), at(DAY, 5), (at(DAY, -3), at(DAY, 5), 4), start_offset=None,
                                end_offset=540, zone="Asia/Tokyo")
        summary = self.derived(DAY, [start_inferred])
        self.assertNotEqual(start_inferred.policy_identity, "none")
        self.assertIn("inferred-attribution", summary.header.evidence_conditions)
        self.assertEqual(summary.header.fallback_timezone_identities, (start_inferred.policy_identity,))
        experienced = simple(2, at(DAY, -3), at(DAY, 5), (at(DAY, -3), at(DAY, 5), 4), start_offset=540,
                             end_offset=540, zone="Asia/Tokyo")
        summary = self.derived(DAY, [experienced])
        self.assertEqual((summary.header.evidence_conditions, summary.header.fallback_timezone_identities), ((), ()))
        # An inferred record that does not contribute names its identity but does not flag the day.
        quarantined = standing(dataclasses.replace(start_inferred, record_id=3), "quarantined")
        summary = self.derived(DAY, [experienced, quarantined])
        self.assertEqual(summary.header.evidence_conditions, ())
        self.assertEqual(summary.header.fallback_timezone_identities, (start_inferred.policy_identity,))

    def test_record_without_a_revision_is_placed_by_its_last_revision(self) -> None:
        for facts in ("quarantined", "policy-pending", "unmodeled", "in-conflict", "failed", "failed-after-quarantine",
                      "conflict-after-failure"):
            with self.subTest(facts):
                item = standing(night(4, DAY - ONE), facts)
                self.assertEqual(len(standings_of(self.derived(DAY - ONE, [item, night(1)]))), 1)
                self.assertEqual(standings_of(self.derived(DAY, [item, night(1)])), {1: "contributing"})
                self.assertEqual(self.derived(DAY - 2 * ONE, [item]).header.primary_state, "missing")
        # A record whose outcome is a revision is placed by that revision, not by a separate last revision (R6).
        current = night(5)
        separate = with_stale_last_revision(current, days=-3)
        self.assertEqual(standings_of(self.derived(DAY, [current], evidence=[separate])), {5: "contributing"})
        self.assertEqual(self.derived(DAY - 3 * ONE, [current], evidence=[separate]).header.primary_state, "missing")
        self.window(DAY, [current], evidence=[separate])

    def test_sessions_of_other_dates_do_not_contribute(self) -> None:
        nights = [night(1), night(2, DAY - ONE), night(3, DAY + ONE), simple(4, at(DAY, 7), at(DAY, 9),
                                                                            (at(DAY, 7), at(DAY, 9), 1))]
        summary = self.derived(DAY, nights)
        self.assertEqual(standings_of(summary), {1: "contributing", 4: "contributing"})
        self.assertEqual([s["record_id"] for s in body_of(summary)["sessions"]], ["1", "4"])
        self.assertEqual(body_of(summary)["totals"]["covered_ns"], str(8 * HOUR + 30 * MIN + 2 * HOUR))


# ---- R7 ----

class R7SourceSelection(Checks):
    def test_single_origin_contributes_without_a_policy(self) -> None:
        summary = self.derived(DAY, [night(1), night(2, shift=10 * MIN), night(3, DAY - ONE, origin=ORIGIN_B)])
        self.assertEqual(standings_of(summary), {1: "contributing", 2: "contributing"})
        self.assertEqual((summary.header.primary_state, summary.header.evidence_conditions,
                          summary.header.source_selection_policy), ("measured", (), None))
        # Records of one origin under another source-system kind are one origin too.
        other = self.derived(DAY, [night(1, kind=OTHER_KIND), night(2, shift=10 * MIN, kind=OTHER_KIND)])
        self.assertEqual(standings_of(other), {1: "contributing", 2: "contributing"})

    def test_several_origins_without_a_policy_are_unresolved(self) -> None:
        # Two origins, even without any overlap: all of the day's eligible sessions are unresolved (Decision 6).
        nap = simple(2, at(DAY, 13), at(DAY, 14), (at(DAY, 13), at(DAY, 14), 2), origin=ORIGIN_B)
        summary = self.derived(DAY, [night(1), nap, night(3, shift=HOUR)])
        self.assertEqual(standings_of(summary), {1: "unresolved", 2: "unresolved", 3: "unresolved"})
        self.assertEqual((summary.header.primary_state, summary.header.evidence_conditions, summary.body_bytes),
                         ("unresolved", ("selection-unresolved",), None))
        with_quarantine = self.derived(DAY, [night(1), nap, standing(night(4), "quarantined")])
        self.assertEqual(with_quarantine.header.primary_state, "quarantined")
        self.derived(DAY, [night(1), nap, night(5, origin=ORIGIN_C, shift=2 * MIN)])
        # One origin string under two source-system kinds is two origins (settles).
        summary = self.derived(DAY, [night(1), night(2, shift=MIN, kind=OTHER_KIND)])
        self.assertEqual(standings_of(summary), {1: "unresolved", 2: "unresolved"})
        self.assertEqual(summary.header.evidence_conditions, ("selection-unresolved",))

    def test_policy_excludes_unlisted_origins(self) -> None:
        nights = [night(1), night(2, origin=ORIGIN_B, shift=5 * MIN),
                  standing(night(3, origin=ORIGIN_B), "quarantined"),
                  standing(night(4, origin=ORIGIN_B), "pending"), standing(night(5, origin=ORIGIN_B), "in-conflict"),
                  simple(6, at(DAY, -1), at(DAY, 2), (at(DAY, -1), at(DAY, 2), 1), origin=ORIGIN_B)]
        summary = self.derived(DAY, nights, [policy(9, ORIGIN_A, first=DAY, last=DAY)])
        # The excluded records have no entry, no standing, no pending failure, and no conflict with origin A.
        self.assertEqual(standings_of(summary), {1: "contributing"})
        self.assertEqual((summary.header.primary_state, summary.header.evidence_conditions), ("measured", ()))
        only_b = self.derived(DAY, nights[:1] + nights[2:3] + nights[4:], [policy(9, ORIGIN_B)])
        self.assertEqual(standings_of(only_b), {3: "quarantined", 5: "in-conflict", 6: "contributing"})
        # A listed pair matches only with its source-system kind: origin A under another kind is another origin.
        other_only = self.derived(DAY, [night(1)], [policy(9, (OTHER_KIND, ORIGIN_A))])
        self.assertEqual((other_only.header.primary_state, standings_of(other_only)), ("missing", {}))
        both = [night(1), night(2, shift=MIN, kind=OTHER_KIND), standing(night(3, kind=OTHER_KIND), "quarantined")]
        self.assertEqual(standings_of(self.derived(DAY, both, [policy(9, ORIGIN_A)])), {1: "contributing"})
        self.assertEqual(standings_of(self.derived(DAY, both, [policy(9, (OTHER_KIND, ORIGIN_A))])),
                         {2: "contributing", 3: "quarantined"})

    def test_policy_combination_admits_listed_origins(self) -> None:
        nights = [night(1), night(2, origin=ORIGIN_B, shift=30 * MIN), night(3, origin=ORIGIN_C, shift=HOUR)]
        combination = policy(4, ORIGIN_A, ORIGIN_B)
        summary = self.derived(DAY, nights, [combination])
        self.assertEqual(standings_of(summary), {1: "contributing", 2: "contributing"})
        self.assertEqual(summary.header.evidence_conditions, ())
        totals = body_of(summary)["totals"]
        self.assertEqual((totals["session_count"], totals["overlapping_session_count"], totals["covered_ns"]),
                         (2, 2, str(9 * HOUR)))
        self.assertEqual(totals["overlap_ns"], str(8 * HOUR))
        everything = self.derived(DAY, nights, [policy(4, ORIGIN_C, ORIGIN_B, ORIGIN_A)])
        self.assertEqual(set(standings_of(everything).values()), {"contributing"})
        # A combination of one origin string under two kinds.
        kinds = self.derived(DAY, [night(1), night(2, shift=MIN, kind=OTHER_KIND)],
                             [policy(4, ORIGIN_A, (OTHER_KIND, ORIGIN_A))])
        self.assertEqual((standings_of(kinds), kinds.header.evidence_conditions),
                         ({1: "contributing", 2: "contributing"}, ()))

    def test_origin_count_ignores_records_without_a_usable_revision(self) -> None:
        for facts in ("quarantined", "failed", "failed-after-revision", "policy-pending", "unmodeled", "in-conflict"):
            with self.subTest(facts):
                other = standing(night(2, origin=ORIGIN_B, shift=MIN), facts)
                summary = self.derived(DAY, [night(1), other])
                self.assertEqual(standings_of(summary)[1], "contributing")
                self.assertNotIn("selection-unresolved", summary.header.evidence_conditions)
                self.assertEqual(summary.header.primary_state, "partial")
        # A usable record of a second origin on another date does not count either.
        self.assertEqual(standings_of(self.derived(DAY, [night(1), night(2, DAY + ONE, origin=ORIGIN_B)])),
                         {1: "contributing"})
        # Origins excluded by the date's policy are not counted.
        summary = self.derived(DAY, [night(1), night(2, origin=ORIGIN_B)], [policy(3, ORIGIN_A, first=DAY)])
        self.assertEqual(standings_of(summary), {1: "contributing"})
        # Nor is origin A under another kind, without a usable revision.
        summary = self.derived(DAY, [night(1), standing(night(2, shift=MIN, kind=OTHER_KIND), "quarantined")])
        self.assertEqual(standings_of(summary), {1: "contributing", 2: "quarantined"})

    def test_policy_is_chosen_by_the_wake_date(self) -> None:
        # Both sessions start on DAY - 1; the policy of DAY admits only B, the policy of DAY - 1 only A.
        policies = [policy(1, ORIGIN_A, last=DAY - ONE), policy(2, ORIGIN_B, first=DAY)]
        a, b = night(1), night(2, origin=ORIGIN_B, shift=5 * MIN)
        summary = self.derived(DAY, [a, b], policies)
        self.assertEqual(standings_of(summary), {2: "contributing"})
        self.assertEqual(summary.header.source_selection_policy, 2)
        evening = self.derived(DAY - ONE, [a, b, night(3, DAY - ONE), night(4, DAY - ONE, ORIGIN_B, shift=MIN)],
                               policies)
        self.assertEqual(standings_of(evening), {3: "contributing"})
        self.assertEqual(evening.header.source_selection_policy, 1)

    def test_header_names_the_applied_policy(self) -> None:
        policies = [policy(17, ORIGIN_A, first=DAY - 5 * ONE, last=DAY - ONE), policy(9, ORIGIN_A, first=DAY, last=DAY),
                    policy(123456789012345678901, ORIGIN_A, first=DAY + ONE)]
        for local_date, expected in ((DAY - 2 * ONE, 17), (DAY, 9), (DAY + 3 * ONE, 123456789012345678901),
                                     (DAY - 6 * ONE, None)):
            with self.subTest(local_date.isoformat()):
                summary = self.derived(local_date, [night(1, local_date)], policies)
                self.assertEqual(summary.header.source_selection_policy, expected)
                self.assertEqual(json.loads(summary.header_bytes)["source_selection_policy"],
                                 None if expected is None else str(expected))
                # The header names the policy even when the day is missing.
                self.assertEqual(self.derived(local_date, [], policies).header.source_selection_policy, expected)


# ---- R8 ----

class R8Standings(Checks):
    def test_source_conflict_is_in_conflict(self) -> None:
        for facts in ("in-conflict", "conflict-after-failure"):
            with self.subTest(facts):
                item = standing(night(2), facts)
                alone = self.derived(DAY, [item])
                self.assertEqual(json.loads(alone.evidence_bytes)["evidence"], [{
                    "record_id": "2", "selection_id": str(item.selection_id), "outcome_id": None,
                    "standing": "in-conflict", "processor_version": None, "policy_identity": None}])
                self.assertEqual((alone.header.primary_state, alone.header.evidence_conditions),
                                 ("unresolved", ("source-conflict",)))
                together = self.derived(DAY, [night(1), item])
                self.assertEqual(together.header.primary_state, "partial")
                # An in-conflict record's stages never conflict with the day's sessions.
                awake = standing(simple(3, at(DAY, -2), at(DAY, 6), (at(DAY, -2), at(DAY, 6), 1)), facts)
                self.assertEqual(standings_of(self.derived(DAY, [night(1), awake]))[1], "contributing")

    def test_failed_job_is_failed_even_with_an_outcome(self) -> None:
        for facts in ("failed", "failed-after-revision", "failed-after-quarantine"):
            with self.subTest(facts):
                item = standing(night(2, shift=MIN), facts)
                summary = self.derived(DAY, [item])
                self.assertEqual(json.loads(summary.evidence_bytes)["evidence"], [{
                    "record_id": "2", "selection_id": str(item.selection_id), "outcome_id": None,
                    "standing": "failed", "processor_version": VERSION, "policy_identity": None}])
                self.assertEqual((summary.header.primary_state, summary.body_bytes), ("failed", None))
                self.assertEqual(self.derived(DAY, [night(1), item]).header.primary_state, "partial")
                # A failed record's old revision neither contributes nor conflicts.
                awake = standing(simple(3, at(DAY, -2), at(DAY, 6), (at(DAY, -2), at(DAY, 6), 1)), facts)
                self.assertEqual(standings_of(self.derived(DAY, [night(1), awake]))[1], "contributing")

    def test_policy_pending_and_quarantine_keep_their_standing(self) -> None:
        pending_policy = standing(night(2, shift=MIN), "policy-pending")
        quarantined = standing(night(3, shift=2 * MIN), "quarantined")
        summary = self.derived(DAY, [night(1), pending_policy, quarantined])
        self.assertEqual(standings_of(summary), {1: "contributing", 2: "policy-pending", 3: "quarantined"})
        self.assertEqual(summary.header.primary_state, "partial")
        totals = body_of(summary)["totals"]
        self.assertEqual((totals["session_count"], totals["covered_ns"]), (1, str(8 * HOUR + 30 * MIN)))
        self.assertEqual(self.derived(DAY, [pending_policy]).header.primary_state, "policy-pending")
        self.assertEqual(self.derived(DAY, [quarantined]).header.primary_state, "quarantined")

    def test_unsettled_record_is_evidence_pending(self) -> None:
        pending = standing(night(2, shift=MIN), "pending")
        self.refused(PENDING, DAY, [night(1), pending])
        self.refused(PENDING, DAY, [pending])
        # A pending record of another date, admitted there, that overlaps an eligible session of the day.
        neighbour = standing(simple(3, at(DAY, 5), at(DAY, 9), start_offset=-600, end_offset=-600), "pending")
        self.assertEqual(neighbour.wake, DAY - ONE)
        self.refused(PENDING, DAY, [night(1), neighbour])
        self.refused(PENDING, DAY, [night(1), neighbour], [policy(4, ORIGIN_A, first=DAY - ONE)])
        # Not when its own date's policy excludes it, when it only touches, or when nothing eligible meets it.
        self.derived(DAY, [night(1), neighbour], [policy(4, ORIGIN_A, first=DAY), policy(5, ORIGIN_B, last=DAY - ONE)])
        touching = standing(simple(5, at(DAY, 6, 30), at(DAY, 9), start_offset=-600, end_offset=-600), "pending")
        self.derived(DAY, [night(1), touching])
        self.derived(DAY, [standing(night(1), "quarantined"), neighbour])
        # Its own date's policy matches its source-system kind as well as its origin.
        other_kind = dataclasses.replace(neighbour, kind=OTHER_KIND)
        self.derived(DAY, [night(1), other_kind], [policy(4, ORIGIN_A, first=DAY - ONE)])
        self.refused(PENDING, DAY, [night(1), other_kind], [policy(4, ORIGIN_A, (OTHER_KIND, ORIGIN_A),
                                                                   first=DAY - ONE)])
        # Excluded by the day's own policy: no failure. On another date with no overlap: no failure.
        self.derived(DAY, [night(1), dataclasses.replace(pending, origin=ORIGIN_B)], [policy(7, ORIGIN_A)])
        self.derived(DAY, [night(1), standing(night(8, DAY - 3 * ONE), "pending")])
        # evidence_window never reports it.
        self.window(DAY, [night(1), pending, neighbour])

    def test_unmodeled_outcome_is_unresolved(self) -> None:
        unmodeled = standing(night(2, shift=MIN), "unmodeled")
        summary = self.derived(DAY, [unmodeled])
        self.assertEqual(json.loads(summary.evidence_bytes)["evidence"], [{
            "record_id": "2", "selection_id": str(unmodeled.selection_id), "outcome_id": str(unmodeled.outcome_id),
            "standing": "unresolved", "processor_version": VERSION, "policy_identity": "none"}])
        self.assertEqual((summary.header.primary_state, summary.header.evidence_conditions), ("unresolved", ()))
        with_one = self.derived(DAY, [night(1), unmodeled])
        self.assertEqual((with_one.header.primary_state, with_one.header.evidence_conditions), ("partial", ()))
        # It takes no part in the day's overlap rules.
        awake = standing(simple(3, at(DAY, -2), at(DAY, 6), (at(DAY, -2), at(DAY, 6), 1), origin=ORIGIN_B), "unmodeled")
        self.assertEqual(standings_of(self.derived(DAY, [night(1), awake]))[1], "contributing")

    def test_entries_carry_the_outcome_facts(self) -> None:
        nights = [
            night(5, ids=(501, 9001, 0)),
            standing(night(6, shift=MIN, ids=(602, 9002, 8002)), "quarantined"),
            standing(night(7, shift=MIN, ids=(703, 9003, 8003)), "policy-pending"),
            standing(night(8, shift=MIN, ids=(804, 9004, 8004)), "failed-after-revision"),
            standing(night(9, shift=MIN, ids=(905, 9005, 8005)), "in-conflict"),
            standing(night(10, shift=MIN, ids=(1006, 9006, 8006)), "unmodeled"),
            dataclasses.replace(standing(simple(11, at(DAY, 7), at(DAY, 8), (at(DAY, 7), at(DAY, 8), 4),
                                                start_offset=None, zone="Europe/Lisbon", ids=(1107, 9007, 8007)),
                                         "quarantined")),
        ]
        summary = self.derived(DAY, nights)
        keys = ("record_id", "selection_id", "outcome_id", "standing", "processor_version", "policy_identity")
        entries = [tuple(entry[key] for key in keys) for entry in json.loads(summary.evidence_bytes)["evidence"]]
        lisbon = nights[-1].policy_identity
        self.assertEqual(entries, [
            ("5", "501", "9001", "contributing", VERSION, "none"),
            ("6", "602", "9002", "quarantined", VERSION, "none"),
            ("7", "703", "9003", "policy-pending", VERSION, "none"),
            ("8", "804", None, "failed", VERSION, None),
            ("9", "905", None, "in-conflict", None, None),
            ("10", "1006", "9006", "unresolved", VERSION, "none"),
            ("11", "1107", "9007", "quarantined", VERSION, lisbon),
        ])
        self.assertEqual(summary.header.coverage, summary_contract.Coverage(1, 1, 1, 1, 1, 2))


# ---- R9 ----

class R9StageClasses(Checks):
    def test_asleep_and_awake_codes_are_classified(self) -> None:
        stages = tuple((at(DAY, k), at(DAY, k + 1), code) for k, code in enumerate(range(8)))
        summary = self.derived(DAY, [simple(1, at(DAY, 0), at(DAY, 8), *stages)])
        totals = body_of(summary)["totals"]
        self.assertEqual((totals["asleep_ns"], totals["awake_ns"], totals["unclassified_ns"]),
                         (str(4 * HOUR), str(3 * HOUR), str(HOUR)))
        self.assertEqual(totals["stage_ns"], {str(code): str(HOUR) for code in range(8)})
        for code in range(8):
            with self.subTest(code=code):
                single = simple(1, at(DAY, 1), at(DAY, 2), (at(DAY, 1), at(DAY, 2), code))
                totals = body_of(self.derived(DAY, [single]))["totals"]
                expected = {"asleep_ns": "0", "awake_ns": "0", "unclassified_ns": "0"}
                expected[{"asleep": "asleep_ns", "awake": "awake_ns", None: "unclassified_ns"}[CLASS[code]]] = str(HOUR)
                self.assertEqual({key: totals[key] for key in expected}, expected)

    def test_unknown_stage_and_gaps_are_unclassified(self) -> None:
        item = simple(1, at(DAY, 0), at(DAY, 6), (at(DAY, 0), at(DAY, 1), 0), (at(DAY, 2), at(DAY, 3), 4),
                      (at(DAY, 4), at(DAY, 4, 30), 0))
        totals = body_of(self.derived(DAY, [item]))["totals"]
        self.assertEqual((totals["unclassified_ns"], totals["unstaged_ns"], totals["asleep_ns"]),
                         (str(5 * HOUR), str(3 * HOUR + 30 * MIN), str(HOUR)))
        self.assertEqual(totals["stage_ns"], {"0": str(HOUR + 30 * MIN), "4": str(HOUR)})

    def test_session_without_stages_is_all_unclassified(self) -> None:
        item = simple(1, at(DAY, 0), at(DAY, 7, 0, 0, 1))
        summary = self.derived(DAY, [item])
        session = body_of(summary)["sessions"][0]
        length = str(7 * HOUR + 1)
        self.assertEqual({key: session[key] for key in ("duration_ns", "unclassified_ns", "unstaged_ns", "asleep_ns",
                                                         "awake_ns", "mixed_stage_ns", "stage_ns")},
                         {"duration_ns": length, "unclassified_ns": length, "unstaged_ns": length, "asleep_ns": "0",
                          "awake_ns": "0", "mixed_stage_ns": "0", "stage_ns": {}})
        self.assertEqual(summary.header.primary_state, "measured")


# ---- R10 ----

class R10OverlapsOnOneWakeDate(Checks):
    def test_same_class_internal_overlap_is_unioned(self) -> None:
        item = simple(1, at(DAY, 0), at(DAY, 4), (at(DAY, 0), at(DAY, 2), 4), (at(DAY, 1), at(DAY, 3), 5),
                      (at(DAY, 1, 30), at(DAY, 2, 30), 4), (at(DAY, 3), at(DAY, 4), 3),
                      (at(DAY, 3, 15), at(DAY, 3, 45), 7))
        summary = self.derived(DAY, [item])
        totals = body_of(summary)["totals"]
        self.assertEqual(standings_of(summary), {1: "contributing"})
        self.assertEqual((totals["asleep_ns"], totals["awake_ns"], totals["covered_ns"]),
                         (str(3 * HOUR), str(HOUR), str(4 * HOUR)))
        self.assertEqual(totals["mixed_stage_ns"], str(2 * HOUR))
        self.assertEqual(totals["stage_ns"], {"3": str(30 * MIN), "4": str(HOUR), "5": str(30 * MIN)})
        self.assertEqual(summary.header.evidence_conditions, ())

    def test_same_class_cross_session_overlap_is_unioned(self) -> None:
        first = simple(1, at(DAY, 0), at(DAY, 4), (at(DAY, 0), at(DAY, 4), 4))
        second = simple(2, at(DAY, 2), at(DAY, 6), (at(DAY, 2), at(DAY, 5), 6), (at(DAY, 5), at(DAY, 6), 1))
        third = simple(3, at(DAY, 7), at(DAY, 8), (at(DAY, 7), at(DAY, 8), 1))
        summary = self.derived(DAY, [first, second, third])
        totals = body_of(summary)["totals"]
        self.assertEqual(set(standings_of(summary).values()), {"contributing"})
        self.assertEqual((totals["covered_ns"], totals["asleep_ns"], totals["awake_ns"], totals["mixed_stage_ns"]),
                         (str(7 * HOUR), str(5 * HOUR), str(2 * HOUR), str(2 * HOUR)))
        self.assertEqual((totals["session_count"], totals["overlapping_session_count"], totals["overlap_ns"]),
                         (3, 2, str(2 * HOUR)))
        # Each session keeps its own figures.
        self.assertEqual([s["asleep_ns"] for s in body_of(summary)["sessions"]], [str(4 * HOUR), str(3 * HOUR), "0"])
        # Identical sessions from a combination count their time once.
        twin = dataclasses.replace(first, record_id=4, origin=ORIGIN_B)
        summary = self.derived(DAY, [first, twin], [policy(1, ORIGIN_A, ORIGIN_B)])
        totals = body_of(summary)["totals"]
        self.assertEqual((totals["covered_ns"], totals["overlap_ns"], totals["stage_ns"]),
                         (str(4 * HOUR), str(4 * HOUR), {"4": str(4 * HOUR)}))

    def test_different_class_overlap_makes_every_involved_session_unresolved(self) -> None:
        asleep = simple(1, at(DAY, 0), at(DAY, 4), (at(DAY, 0), at(DAY, 4), 4))
        awake = simple(2, at(DAY, 3, 59, 59, 999_999_999), at(DAY, 5), (at(DAY, 3, 59, 59, 999_999_999), at(DAY, 5), 7))
        apart = simple(3, at(DAY, 6), at(DAY, 7), (at(DAY, 6), at(DAY, 7), 2))
        summary = self.derived(DAY, [asleep, awake, apart])
        self.assertEqual(standings_of(summary), {1: "unresolved", 2: "unresolved", 3: "contributing"})
        self.assertEqual((summary.header.primary_state, summary.header.evidence_conditions),
                         ("partial", ("classification-conflict",)))
        self.assertEqual(body_of(summary)["totals"]["covered_ns"], str(HOUR))
        # A conflict inside one session makes only that session unresolved.
        inside = simple(4, at(DAY, 8), at(DAY, 10), (at(DAY, 8), at(DAY, 10), 2), (at(DAY, 9), at(DAY, 9, 1), 3))
        summary = self.derived(DAY, [inside, apart])
        self.assertEqual(standings_of(summary), {3: "contributing", 4: "unresolved"})
        # A chain: 5 conflicts with 6 and 6 with 7; 8 overlaps 6 in the same class only and still contributes.
        chain = [simple(5, at(DAY, 0), at(DAY, 2), (at(DAY, 0), at(DAY, 2), 5)),
                 simple(6, at(DAY, 1), at(DAY, 4), (at(DAY, 1), at(DAY, 3), 1), (at(DAY, 3), at(DAY, 4), 4)),
                 simple(7, at(DAY, 3, 30), at(DAY, 5), (at(DAY, 3, 30), at(DAY, 5), 3)),
                 simple(8, at(DAY, 2, 30), at(DAY, 3), (at(DAY, 2, 30), at(DAY, 3), 7))]
        summary = self.derived(DAY, chain)
        self.assertEqual(standings_of(summary), {5: "unresolved", 6: "unresolved", 7: "unresolved", 8: "contributing"})
        # With a selection conflict as well, both conditions are reported.
        both = self.derived(DAY, [asleep, dataclasses.replace(awake, origin=ORIGIN_B)])
        self.assertEqual(both.header.evidence_conditions, ("classification-conflict", "selection-unresolved"))

    def test_unclassified_time_never_conflicts(self) -> None:
        unknown = simple(1, at(DAY, 0), at(DAY, 4), (at(DAY, 0), at(DAY, 4), 0))
        awake = simple(2, at(DAY, 1), at(DAY, 2), (at(DAY, 1), at(DAY, 2), 1))
        gap = simple(3, at(DAY, 1), at(DAY, 3), (at(DAY, 2, 30), at(DAY, 3), 4))
        summary = self.derived(DAY, [unknown, awake, gap])
        self.assertEqual(set(standings_of(summary).values()), {"contributing"})
        totals = body_of(summary)["totals"]
        # The classified stage gives covered unknown time its class.
        self.assertEqual((totals["awake_ns"], totals["asleep_ns"], totals["unclassified_ns"]),
                         (str(HOUR), str(30 * MIN), str(2 * HOUR + 30 * MIN)))
        self.assertEqual((totals["mixed_stage_ns"], totals["unstaged_ns"]), (str(HOUR + 30 * MIN), "0"))
        inside = simple(4, at(DAY, 5), at(DAY, 7), (at(DAY, 5), at(DAY, 7), 0), (at(DAY, 5), at(DAY, 6), 6),
                        (at(DAY, 6), at(DAY, 7), 7))
        self.assertEqual(standings_of(self.derived(DAY, [inside])), {4: "contributing"})

    def test_touching_intervals_do_not_overlap(self) -> None:
        first = simple(1, at(DAY, 0), at(DAY, 2), (at(DAY, 0), at(DAY, 1), 4), (at(DAY, 1), at(DAY, 2), 1))
        second = simple(2, at(DAY, 2), at(DAY, 3), (at(DAY, 2), at(DAY, 3), 3))
        third = simple(3, at(DAY, 3), at(DAY, 3, 0, 0, 1), (at(DAY, 3), at(DAY, 3, 0, 0, 1), 2))
        summary = self.derived(DAY, [first, second, third])
        self.assertEqual(set(standings_of(summary).values()), {"contributing"})
        totals = body_of(summary)["totals"]
        self.assertEqual((totals["overlapping_session_count"], totals["overlap_ns"], totals["mixed_stage_ns"]),
                         (0, "0", "0"))
        self.assertEqual(totals["covered_ns"], str(3 * HOUR + 1))
        # Across wake dates too: a session ending exactly when the next begins is not unallocatable.
        evening = simple(4, at(DAY, -6), at(DAY, 0), (at(DAY, -6), at(DAY, 0), 1), start_offset=-60, end_offset=-60)
        self.assertEqual(evening.wake, DAY - ONE)
        self.assertEqual(self.derived(DAY, [first, evening]).header.evidence_conditions, ())


# ---- R11 ----

class R11OverlapsAcrossWakeDates(Checks):
    def pair(self, code_late: int = 4):
        # One night written by two apps with different offsets: one ends 09:30 on DAY, the other 22:00 the day before.
        east = simple(1, at(DAY, -4), at(DAY, 4), (at(DAY, -4), at(DAY, 4), 4), start_offset=330, end_offset=330)
        west = simple(2, at(DAY, -6), at(DAY, 3), (at(DAY, -6), at(DAY, 3), code_late), origin=ORIGIN_B,
                      start_offset=-300, end_offset=-300)
        self.assertEqual((east.wake, west.wake), (DAY, DAY - ONE))
        return east, west

    def test_overlap_across_wake_dates_is_unresolved_on_both_dates(self) -> None:
        east, west = self.pair()
        for local_date, record in ((DAY, 1), (DAY - ONE, 2)):
            with self.subTest(local_date.isoformat()):
                summary = self.derived(local_date, [east, west])
                self.assertEqual(standings_of(summary), {record: "unresolved"})
                self.assertEqual((summary.header.primary_state, summary.header.evidence_conditions),
                                 ("unresolved", ("unallocatable-interval",)))
        # With different classes, classification-conflict is reported as well.
        east, west = self.pair(code_late=1)
        for local_date in (DAY, DAY - ONE):
            summary = self.derived(local_date, [east, west])
            self.assertEqual(summary.header.evidence_conditions, ("classification-conflict", "unallocatable-interval"))
        # Only the overlapping session is affected; the day's other session still contributes.
        nap = simple(3, at(DAY, 12), at(DAY, 13), (at(DAY, 12), at(DAY, 13), 2))
        summary = self.derived(DAY, [east, west, nap])
        self.assertEqual(standings_of(summary), {1: "unresolved", 3: "contributing"})
        # A neighbour unresolved on its own date by R7 is still eligible here.
        east, west = self.pair()
        rival = simple(4, at(DAY, -8), at(DAY, 2), origin=ORIGIN_C, start_offset=-300, end_offset=-300)
        summary = self.derived(DAY - ONE, [east, west, rival])
        self.assertEqual(standings_of(summary), {2: "unresolved", 4: "unresolved"})
        self.assertEqual(summary.header.evidence_conditions, ("selection-unresolved", "unallocatable-interval"))
        self.assertEqual(standings_of(self.derived(DAY, [east, west, rival])), {1: "unresolved"})

    def test_ineligible_neighbour_does_not_affect_the_day(self) -> None:
        east, west = self.pair(code_late=1)
        for facts in ("quarantined", "failed", "failed-after-revision", "policy-pending", "unmodeled", "in-conflict"):
            with self.subTest(facts):
                summary = self.derived(DAY, [east, standing(west, facts)])
                self.assertEqual(standings_of(summary), {1: "contributing"})
                self.assertEqual(summary.header.evidence_conditions, ())
        # A neighbour its own date's policy excludes does not affect the day either.
        policies = [policy(1, ORIGIN_A, last=DAY - ONE), policy(2, ORIGIN_A, ORIGIN_B, first=DAY)]
        self.assertEqual(standings_of(self.derived(DAY, [east, west], policies)), {1: "contributing"})
        # But a neighbour its own date's policy admits does, even when the day's policy would exclude it.
        policies = [policy(1, ORIGIN_B, last=DAY - ONE), policy(2, ORIGIN_A, first=DAY)]
        self.assertEqual(standings_of(self.derived(DAY, [east, west], policies)), {1: "unresolved"})
        # Its own date's policy matches the neighbour's source-system kind as well as its origin.
        other_west = dataclasses.replace(west, kind=OTHER_KIND)
        self.assertEqual(standings_of(self.derived(DAY, [east, other_west], policies)), {1: "contributing"})
        policies = [policy(1, (OTHER_KIND, ORIGIN_B), last=DAY - ONE), policy(2, ORIGIN_A, first=DAY)]
        self.assertEqual(standings_of(self.derived(DAY, [east, other_west], policies)), {1: "unresolved"})

    def test_cross_date_overlap_never_double_counts_in_a_range(self) -> None:
        unallocatable = 0
        for seed in range(24):
            nights = generated_nights(2000 + seed)
            policies = generated_policies(2000 + seed)
            contributed: list[tuple[date, Night]] = []
            covered_sum = 0
            for local_date in GENERATED_DATES + (DAY - 4 * ONE, DAY + 4 * ONE):
                with self.subTest(seed=seed, date=local_date.isoformat()):
                    summary = self.derived(local_date, nights, policies)
                    body = body_of(summary)
                    unallocatable += "unallocatable-interval" in summary.header.evidence_conditions
                    if body is None:
                        continue
                    covered_sum += int(body["totals"]["covered_ns"])
                    by_id = {item.record_id: item for item in nights}
                    contributed += [(local_date, by_id[int(s["record_id"])]) for s in body["sessions"]]
            for (left_date, left), (right_date, right) in itertools.combinations(contributed, 2):
                if left_date != right_date:
                    self.assertFalse(overlap(left, right), (left.record_id, right.record_id))
            # So the range's covered time is the sum of its days' covered time.
            union = figures([item for _, item in contributed])["covered"] if contributed else 0
            self.assertEqual(union, covered_sum)
        self.assertGreater(unallocatable, 10)


# ---- R12 ----

class R12PrimaryStateAndSummary(Checks):
    def test_no_session_is_missing(self) -> None:
        for nights in ([], [night(1, DAY - ONE)], [standing(night(1, DAY + ONE), "quarantined")]):
            with self.subTest(len(nights)):
                summary = self.derived(DAY, nights)
                self.assertEqual((summary.header.primary_state, summary.body_bytes, summary.header.body_sha256),
                                 ("missing", None, None))
                self.assertEqual(summary.header.coverage, summary_contract.Coverage(0, 0, 0, 0, 0, 0))

    def test_only_contributors_is_measured(self) -> None:
        summary = self.derived(DAY, [night(1), night(2, shift=3 * MIN)])
        self.assertEqual(summary.header.primary_state, "measured")
        self.assertEqual(summary.header.coverage, summary_contract.Coverage(2, 0, 0, 0, 0, 0))

    def test_contributor_and_non_contributor_is_partial(self) -> None:
        for facts in ("quarantined", "failed", "policy-pending", "unmodeled", "in-conflict"):
            with self.subTest(facts):
                summary = self.derived(DAY, [night(1), standing(night(2), facts)])
                self.assertEqual(summary.header.primary_state, "partial")
        apart = simple(3, at(DAY, 7), at(DAY, 8), (at(DAY, 7), at(DAY, 8), 2))
        conflict = simple(4, at(DAY, 0), at(DAY, 1), (at(DAY, 0), at(DAY, 1), 1))
        self.assertEqual(self.derived(DAY, [night(1), apart, conflict]).header.primary_state, "partial")

    def test_no_contributor_takes_the_no_value_state(self) -> None:
        cases = (
            (("failed", "quarantined", "policy-pending", "unmodeled"), "failed"),
            (("quarantined", "policy-pending", "in-conflict"), "quarantined"),
            (("policy-pending", "unmodeled", "in-conflict"), "policy-pending"),
            (("unmodeled",), "unresolved"),
            (("in-conflict",), "unresolved"),
            (("in-conflict", "unmodeled"), "unresolved"),
        )
        for facts, state in cases:
            with self.subTest(facts=facts):
                nights = [standing(night(k + 1, shift=k * MIN), name) for k, name in enumerate(facts)]
                summary = self.derived(DAY, nights)
                self.assertEqual((summary.header.primary_state, summary.body_bytes), (state, None))
        both = self.derived(DAY, [night(1), night(2, origin=ORIGIN_B), standing(night(3), "policy-pending")])
        self.assertEqual(both.header.primary_state, "policy-pending")

    def test_reported_conditions_are_exact(self) -> None:
        east = simple(1, at(DAY, -4), at(DAY, 4), (at(DAY, -4), at(DAY, 4), 4), start_offset=330, end_offset=330)
        west = simple(2, at(DAY, -6), at(DAY, 3), (at(DAY, -6), at(DAY, 3), 1), start_offset=-300, end_offset=-300)
        awake = simple(3, at(DAY, 1), at(DAY, 2), (at(DAY, 1), at(DAY, 2), 3), origin=ORIGIN_B)
        cases = {
            (): [night(1), standing(night(5), "unmodeled")],
            ("selection-unresolved",): [night(1), night(2, origin=ORIGIN_B, shift=10 * HOUR)],
            ("classification-conflict",): [east, dataclasses.replace(awake, origin=ORIGIN_A)],
            ("unallocatable-interval",): [simple(1, at(DAY, -4), at(DAY, 4), (at(DAY, -4), at(DAY, 4), 4),
                                                 start_offset=330, end_offset=330),
                                          dataclasses.replace(west, stages=((at(DAY, -6), at(DAY, 3), 2),))],
            ("classification-conflict", "unallocatable-interval"): [east, west],
            ("classification-conflict", "selection-unresolved", "unallocatable-interval"): [east, west, awake],
        }
        for reported, nights in cases.items():
            with self.subTest(reported=reported):
                summary = self.derived(DAY, nights)
                self.assertEqual(model(DAY, nights).reported, reported)
                computed = set(summary.header.evidence_conditions) - set(summary_contract.COMPUTED_CONDITIONS)
                self.assertEqual(tuple(sorted(computed)), reported)
        # A conflict inside several sessions is reported once; source-conflict and inferred-attribution come from
        # summary-contract@1.
        summary = self.derived(DAY, [east, dataclasses.replace(awake, origin=ORIGIN_A),
                                     dataclasses.replace(awake, record_id=4, origin=ORIGIN_A),
                                     standing(night(6), "in-conflict")])
        self.assertEqual(summary.header.evidence_conditions, ("classification-conflict", "source-conflict"))

    def test_summary_decodes_with_summary_contract(self) -> None:
        cases = [
            (DAY, [night(1), standing(night(2), "in-conflict")]),
            (DAY, [simple(1, at(DAY, 1), at(DAY, 2), start_offset=None, end_offset=None, zone="Europe/Dublin")]),
            (DAY, []),
            (DAY, [night(1), night(2, origin=ORIGIN_B)]),
        ] + [(DAY, generated_nights(3000 + seed)) for seed in range(6)]
        for local_date, nights in cases:
            with self.subTest(len(nights)):
                summary = self.derived(local_date, nights)
                decoded = summary_contract.decode_summary(summary.header_bytes, summary.evidence_bytes,
                                                          summary.body_bytes)
                self.assertEqual(decoded, summary)
                self.assertEqual(summary.header.derivation_version, V1)
                self.assertEqual((summary.header.measure, summary.header.record_type), (MEASURE, RECORD_TYPE))
                self.assertEqual(summary.header.processor_version, VERSION)

    def test_positions_pass_through(self) -> None:
        position = summary_contract.DeliveryPosition
        positions = [position("installation-z", 3, datetime(2026, 1, 16, 8, tzinfo=UTC),
                              datetime(2026, 1, 16, 9, tzinfo=UTC)),
                     position("installation-10", 2**66, datetime(2026, 1, 15, 23, 59, 59, 999999,
                                                                 tzinfo=timezone(timedelta(hours=-3))),
                              datetime(2026, 1, 16, 3, 0, 0, 1, tzinfo=UTC)),
                     position("installation-9", 1, datetime(2026, 1, 16, tzinfo=UTC),
                              datetime(2026, 1, 16, tzinfo=UTC))]
        summary = self.derived(DAY, [night(1)], positions=positions, given_positions=iter(positions))
        self.assertEqual([p.installation_id for p in summary.header.watermark.positions],
                         ["installation-10", "installation-9", "installation-z"])
        expected = summary_contract.build_summary(
            measure=MEASURE, record_type=RECORD_TYPE, local_date=DAY, derivation_version=V1,
            processor_version=VERSION, source_selection_policy=None, evidence=(), reported_conditions=(),
            positions=positions, body=None)
        self.assertEqual(summary.header.watermark.positions, expected.header.watermark.positions)
        for given in (tuple(positions), (p for p in positions), list(reversed(positions))):
            self.assertEqual(self.derive(DAY, [night(1)], positions=given).header_bytes, summary.header_bytes)
        self.derived(DAY, [], positions=positions, given_positions=(p for p in positions))


# ---- R13 ----

SPEC_EXAMPLE = {
    "sessions": [{
        "record_id": "41", "start_time": "2026-11-27T22:41:05.250Z", "end_time": "2026-11-28T06:30:00Z",
        "duration_ns": "28134750000000", "asleep_ns": "25200000000000", "awake_ns": "1800000000000",
        "unclassified_ns": "1134750000000", "unstaged_ns": "1134750000000", "mixed_stage_ns": "0",
        "stage_ns": {"1": "1800000000000", "4": "16200000000000", "5": "5400000000000", "6": "3600000000000"},
    }],
    "totals": {
        "session_count": 1, "overlapping_session_count": 0, "covered_ns": "28134750000000", "overlap_ns": "0",
        "asleep_ns": "25200000000000", "awake_ns": "1800000000000", "unclassified_ns": "1134750000000",
        "unstaged_ns": "1134750000000", "mixed_stage_ns": "0",
        "stage_ns": {"1": "1800000000000", "4": "16200000000000", "5": "5400000000000", "6": "3600000000000"},
    },
}

DECIMAL = re.compile(r"(0|[1-9][0-9]*)")


class R13Body(Checks):
    def test_body_bytes_match_the_model(self) -> None:
        # The Interface's own example, byte for byte.
        wake = date(2026, 11, 28)
        example = simple(41, at(wake, -2, 41, 5, 250_000_000), at(wake, 6, 30), (at(wake, -1), at(wake, 3, 30), 4),
                         (at(wake, 3, 30), at(wake, 5), 5), (at(wake, 5), at(wake, 6), 6),
                         (at(wake, 6), at(wake, 6, 30), 1))
        summary = self.derived(wake, [example])
        self.assertEqual(summary.body_bytes, encoded(SPEC_EXAMPLE))
        self.assertEqual(summary.header.body_sha256, sha(encoded(SPEC_EXAMPLE)))
        # Generated days across seven dates, with many overlaps, touching sessions, sessions across midnight and
        # across offsets, every standing, and policies. The model finds every rule at work in them.
        seen = collections.Counter()
        for seed in GENERATED_SEEDS:
            nights, policies = generated_nights(seed), generated_policies(seed)
            for local_date in GENERATED_DATES:
                with self.subTest(seed=seed, date=local_date.isoformat()):
                    expected = model(local_date, nights, policies)
                    if expected.failure is not None:
                        self.refused(expected.failure, local_date, nights, policies)
                        continue
                    self.derived(local_date, nights, policies)
                    seen["derivations"] += 1
                    seen["bodies"] += expected.body is not None
                    seen["sessions"] += 0 if expected.body is None else len(expected.body["sessions"])
                    seen.update(expected.reported)
                    seen.update(entry[3] for entry in expected.entries)
        self.assertEqual(seen["derivations"], len(GENERATED_SEEDS) * len(GENERATED_DATES))
        self.assertGreater(seen["bodies"], 60)
        self.assertGreater(seen["sessions"], 100)
        for name in ("selection-unresolved", "classification-conflict", "unallocatable-interval", "unresolved",
                     "failed", "in-conflict", "policy-pending", "quarantined"):
            self.assertGreater(seen[name], 10, name)

    def test_body_lists_only_contributing_sessions_in_order(self) -> None:
        nights = [
            simple(10, at(DAY, 2), at(DAY, 3)), simple(9, at(DAY, 2), at(DAY, 3)), simple(100, at(DAY, 1), at(DAY, 5)),
            simple(2, at(DAY, 2), at(DAY, 2, 30)), simple(11, at(DAY, 0, 59, 59, 999_999_999), at(DAY, 9)),
            standing(simple(1, at(DAY, 0), at(DAY, 1)), "quarantined"), standing(simple(3, at(DAY, 0), at(DAY, 1)),
                                                                                 "in-conflict"),
            simple(4, at(DAY, 4), at(DAY, 5), (at(DAY, 4), at(DAY, 5), 2)), simple(5, at(DAY, 4), at(DAY, 5),
                                                                                  (at(DAY, 4), at(DAY, 5), 7)),
        ]
        summary = self.derived(DAY, nights)
        self.assertEqual([s["record_id"] for s in body_of(summary)["sessions"]], ["11", "100", "2", "9", "10"])
        self.assertEqual(body_of(summary)["totals"]["session_count"], 5)
        self.assertEqual(set(standings_of(summary)) - {int(s["record_id"]) for s in body_of(summary)["sessions"]},
                         {1, 3, 4, 5})
        # Exact instant text, whatever its width.
        widths = [simple(20, at(DAY, 1), at(DAY, 2), width=9), simple(21, at(DAY, 3), at(DAY, 4), width=6),
                  simple(22, at(DAY, 5, 0, 0, 120_000_000), at(DAY, 6), width=9)]
        sessions = body_of(self.derived(DAY, widths))["sessions"]
        self.assertEqual([(s["start_time"], s["end_time"]) for s in sessions], [
            ("2026-01-16T01:00:00.000000000Z", "2026-01-16T02:00:00.000000000Z"),
            ("2026-01-16T03:00:00.000000Z", "2026-01-16T04:00:00.000000Z"),
            ("2026-01-16T05:00:00.120000000Z", "2026-01-16T06:00:00.000000000Z")])

    def test_durations_are_exact_nanoseconds(self) -> None:
        item = simple(1, at(DAY, 0, 0, 0, 1), at(DAY, 7, 0, 0, 999_999_999),
                      (at(DAY, 0, 0, 0, 1), at(DAY, 1, 0, 0, 3), 4), (at(DAY, 1, 0, 0, 3), at(DAY, 1, 0, 0, 4), 1),
                      (at(DAY, 2, 0, 0, 7), at(DAY, 7, 0, 0, 999_999_999), 0))
        summary = self.derived(DAY, [item])
        session = body_of(summary)["sessions"][0]
        self.assertEqual(session["duration_ns"], str(7 * HOUR + 999_999_998))
        self.assertEqual(session["asleep_ns"], str(HOUR + 2))
        self.assertEqual(session["awake_ns"], "1")
        self.assertEqual(session["unstaged_ns"], str(HOUR + 3))
        for container in (session, body_of(summary)["totals"]):
            for key, value in container.items():
                if key.endswith("_ns") and key != "stage_ns":
                    self.assertIs(type(value), str, key)
                    self.assertRegex(value, DECIMAL)
            for value in container["stage_ns"].values():
                self.assertRegex(value, DECIMAL)
        self.assertIn(b'"session_count":1', summary.body_bytes)
        self.assertIn(b'"overlapping_session_count":0', summary.body_bytes)
        self.assertIn(b'"mixed_stage_ns":"0"', summary.body_bytes)
        self.assertNotIn(b".", summary.body_bytes.replace(b".000000001Z", b"").replace(b".999999999Z", b""))

    def test_per_session_figures_partition_the_session(self) -> None:
        checked = 0
        for seed in range(20):
            nights = generated_nights(4000 + seed)
            for local_date in GENERATED_DATES:
                expected = model(local_date, nights)
                if expected.failure is not None or expected.body is None:
                    continue
                summary = self.derived(local_date, nights)
                for session in body_of(summary)["sessions"]:
                    duration = int(session["duration_ns"])
                    self.assertGreater(duration, 0)
                    self.assertEqual(int(session["asleep_ns"]) + int(session["awake_ns"])
                                     + int(session["unclassified_ns"]), duration)
                    self.assertEqual(int(session["unstaged_ns"]) + int(session["mixed_stage_ns"])
                                     + sum(map(int, session["stage_ns"].values())), duration)
                    self.assertNotIn("0", list(session["stage_ns"].values()))
                    checked += 1
        self.assertGreater(checked, 30)

    def test_day_totals_partition_the_covered_time(self) -> None:
        checked = 0
        for seed in range(20):
            nights, policies = generated_nights(5000 + seed), generated_policies(5000 + seed)
            for local_date in GENERATED_DATES:
                expected = model(local_date, nights, policies)
                if expected.failure is not None or expected.body is None:
                    continue
                totals = body_of(self.derived(local_date, nights, policies))["totals"]
                covered = int(totals["covered_ns"])
                self.assertEqual(int(totals["asleep_ns"]) + int(totals["awake_ns"]) + int(totals["unclassified_ns"]),
                                 covered)
                self.assertEqual(int(totals["unstaged_ns"]) + int(totals["mixed_stage_ns"])
                                 + sum(map(int, totals["stage_ns"].values())), covered)
                sessions = body_of(self.derived(local_date, nights, policies))["sessions"]
                self.assertEqual(sum(int(s["duration_ns"]) for s in sessions) - covered, int(totals["overlap_ns"]))
                self.assertEqual(totals["session_count"], len(sessions))
                checked += 1
        self.assertGreater(checked, 25)

    def test_stage_breakdown_separates_mixed_and_unstaged_time(self) -> None:
        item = simple(1, at(DAY, 0), at(DAY, 6), (at(DAY, 0), at(DAY, 2), 5), (at(DAY, 1), at(DAY, 3), 6),
                      (at(DAY, 1, 30), at(DAY, 2, 30), 0), (at(DAY, 4), at(DAY, 5), 7), (at(DAY, 4), at(DAY, 5), 7))
        session = body_of(self.derived(DAY, [item]))["sessions"][0]
        # 0-1 deep; 1-1:30 deep and REM; 1:30-2 deep, REM, unknown; 2-2:30 REM and unknown; 2:30-3 REM;
        # 3-4 unstaged; 4-5 two equal awake-in-bed stages, one code; 5-6 unstaged.
        self.assertEqual(session["stage_ns"], {"5": str(HOUR), "6": str(30 * MIN), "7": str(HOUR)})
        self.assertEqual(session["mixed_stage_ns"], str(HOUR + 30 * MIN))
        self.assertEqual(session["unstaged_ns"], str(2 * HOUR))
        self.assertEqual((session["asleep_ns"], session["awake_ns"], session["unclassified_ns"]),
                         (str(3 * HOUR), str(HOUR), str(2 * HOUR)))

    def test_long_sessions_stay_exact(self) -> None:
        # 150 days and 3 ns: more than 2**53 ns, and odd, so binary64 cannot hold it.
        start = at(date(2026, 1, 1), 0, 0, 0, 1)
        end = start + 150 * DAY_NS + 3
        long = simple(1, start, end, (start, start + 120 * DAY_NS + 1, 4), (start + 120 * DAY_NS + 1, end - 1, 1))
        self.assertGreater(end - start, 2**53)
        self.assertNotEqual(int(float(end - start)), end - start)
        summary = self.derived(long.wake, [long])
        session = body_of(summary)["sessions"][0]
        self.assertEqual(session["duration_ns"], str(end - start))
        self.assertEqual(session["asleep_ns"], str(120 * DAY_NS + 1))
        self.assertEqual(session["awake_ns"], str(30 * DAY_NS + 1))
        self.assertEqual(session["unstaged_ns"], "1")
        self.assertEqual(body_of(summary)["totals"]["covered_ns"], str(end - start))
        # Two long sessions overlapping in the same class.
        longer = dataclasses.replace(long, record_id=2, end=end + 2 * HOUR)
        other = simple(3, start + 3, end + 2 * HOUR, (start + 3, start + 110 * DAY_NS, 5))
        totals = body_of(self.derived(other.wake, [longer, other]))["totals"]
        self.assertEqual(int(totals["covered_ns"]), end + 2 * HOUR - start)
        self.assertEqual(int(totals["overlap_ns"]), end + 2 * HOUR - start - 3)
        self.assertEqual(int(totals["mixed_stage_ns"]), 110 * DAY_NS - 3)
        self.assertEqual(totals["overlapping_session_count"], 2)


# ---- R14 ----

LARGE_CACHE: list = []


class R14Scale(Checks):
    def test_large_day_is_derived(self) -> None:
        if not LARGE_CACHE:
            nights = large_nights()
            LARGE_CACHE.append((nights, [evidence_of(item) for item in nights]))
        nights, evidence = LARGE_CACHE[0]
        self.assertEqual((len(nights), sum(len(item.stages) for item in nights)), (200, 100_000))
        policies = [policy(1, ORIGIN_A, ORIGIN_B, first=DAY, last=DAY)]
        expected = model(DAY, nights, policies)
        timer = hasattr(signal, "setitimer") and hasattr(signal, "SIGALRM")
        if timer:
            def expire(signum, frame):
                raise LargeTimeout(f"the derivation ran past {LARGE_LIMIT_SECONDS} s")
            previous = signal.signal(signal.SIGALRM, expire)
            signal.setitimer(signal.ITIMER_REAL, LARGE_LIMIT_SECONDS)
        try:
            started = time.perf_counter()
            summary = derive_sleep_summary(local_date=DAY, processor_version=VERSION, evidence=evidence,
                                           policies=policies, positions=POSITIONS)
            elapsed = time.perf_counter() - started
        finally:
            if timer:
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, previous)
        self.assertLess(elapsed, LARGE_LIMIT_SECONDS)
        self.assert_matches(summary, expected)
        totals = body_of(summary)["totals"]
        self.assertEqual(totals["session_count"], LARGE_SESSIONS)
        self.assertGreater(int(totals["overlap_ns"]), 0)
        self.assertGreater(int(totals["mixed_stage_ns"]), 0)
        # Where one session alone covers a second, its own code shows; elsewhere the codes are mixed.
        self.assertLessEqual({"0", "1", "2", "3", "6"}, set(totals["stage_ns"]))


# ---- R15 ----

class R15HealthDataFree(Checks):
    def captured(self, operation: str, arguments: dict) -> SleepSummaryFailure:
        # assertRaises clears the traceback, so the failure is caught by hand while its traceback is attached.
        call = derive_sleep_summary if operation == "derive" else evidence_window
        try:
            call(**arguments)
        except SleepSummaryFailure as failure:
            return failure
        self.fail("the call did not raise SleepSummaryFailure")

    def check_failure(self, failure: SleepSummaryFailure, arguments: dict, name: str) -> None:
        self.assertIs(type(failure), SleepSummaryFailure)
        self.assertEqual((failure.args, failure.failure), ((name,), name))
        self.assertIsNone(failure.__cause__)
        self.assertIsNone(failure.__context__)
        for text in (str(failure), repr(failure), repr(failure.args), repr(vars(failure)),
                     "".join(traceback.format_exception(failure))):
            self.assert_marker_free(text)
        forbidden = input_objects(arguments)
        # The failure's own arguments and attributes hold no input object, through any holder the walker opens,
        # not only through their repr.
        self.assertFalse(held(failure.args, forbidden, set()), "failure arguments")
        self.assertFalse(held(vars(failure), forbidden, set()), "failure attributes")
        # The caller's own frames hold its input; every frame after them belongs to the call.
        tb = failure.__traceback__
        while tb is not None and tb.tb_frame.f_code.co_filename == __file__:
            tb = tb.tb_next
        if tb is None:
            return
        rendered = "".join(traceback.TracebackException(type(failure), failure, tb, capture_locals=True).format())
        self.assert_marker_free(rendered)
        while tb is not None:
            for local, value in tb.tb_frame.f_locals.items():
                self.assertFalse(held(value, forbidden, set()), f"{tb.tb_frame.f_code.co_name}: {local}")
            tb = tb.tb_next

    def check_three_ways(self, case: str, operation: str, arguments: dict, name: str) -> None:
        with self.subTest(case, caller="none"):
            self.check_failure(self.captured(operation, arguments), arguments, name)
        with self.subTest(case, caller="handling ValueError"):
            try:
                raise ValueError(MARKER_ORIGIN, MARKER_RECORD, marker_nights())
            except ValueError:
                failure = self.captured(operation, arguments)
            self.check_failure(failure, arguments, name)
        with self.subTest(case, caller="handling JSONDecodeError"):
            try:
                json.loads('{"origin": "%s", "record": %d,}' % (MARKER_ORIGIN, MARKER_RECORD))
            except json.JSONDecodeError:
                failure = self.captured(operation, arguments)
            self.check_failure(failure, arguments, name)

    def test_failures_carry_only_their_name(self) -> None:
        summary = derive_sleep_summary(**marker_arguments())
        self.assertEqual(standings_of(summary), {MARKER_RECORD: "contributing", MARKER_RECORD + 1: "quarantined",
                                                 MARKER_RECORD + 2: "in-conflict"})
        cases = failure_cases()
        self.assertEqual({failure for _, _, _, failure in cases}, {INVALID, UNSUPPORTED, PENDING})
        for case, operation, arguments, name in cases:
            self.check_three_ways(case, operation, arguments, name)

    def test_reprs_carry_no_times_values_or_origins(self) -> None:
        revision = evidence_of(marker_nights()[0]).last_revision
        outcome = SleepOutcome(MARKER_RECORD, "quarantine", VERSION, "none", None, None)
        values = [
            revision,
            outcome,
            SleepEvidence(1, MARKER_KIND, MARKER_ORIGIN, 2, "projection", revision, False, revision),
            SleepEvidence(3, MARKER_KIND, MARKER_ORIGIN, 4, "conflict", None, True, revision),
            SelectionPolicy(5, ((MARKER_KIND, MARKER_ORIGIN),), MARKER_DAY, date(2026, 3, 13)),
            SelectionPolicy(6, ((HC, MARKER_ORIGIN), (MARKER_KIND, ORIGIN_A)), None, MARKER_DAY),
        ]
        for value in values:
            with self.subTest(type(value).__name__):
                for text in (repr(value), str(value)):
                    for marker in (MARKER_KIND, MARKER_ORIGIN, MARKER_TITLE, MARKER_IDENTITY, str(MARKER_FRACTION),
                                   MARKER_DAY.isoformat(), "2026, 3, 14", "2026, 3, 13", "2026-03-13", "b'", 'b"',
                                   "T06:30", "stages"):
                        self.assertNotIn(marker, text)
        # Identities, kinds, and flags remain visible.
        self.assertIn("conflict", repr(values[3]))
        self.assertIn("True", repr(values[3]))
        self.assertIn("quarantine", repr(outcome))

    def test_upstream_defect_is_invariant_violated(self) -> None:
        real = summary_contract.build_summary
        refusals: list[str] = []

        def refusing(failure_name):
            def stand_in(**kwargs):
                evidence = tuple(kwargs["evidence"])
                conditions = tuple(kwargs["reported_conditions"])
                held_values = (kwargs, evidence, conditions)
                if not refusals and (evidence or conditions or kwargs["body"] is not None):
                    # Refuse once, for the values the derivation built, holding them in this frame.
                    refusals.append(failure_name)
                    raise summary_contract.SummaryContractFailure(failure_name)
                del held_values
                return real(**{**kwargs, "evidence": evidence, "reported_conditions": conditions})
            return stand_in

        days = {
            "measured": [night(1)],
            "unresolved": [night(1), night(2, origin=ORIGIN_B)],
            "quarantined": [standing(night(3), "quarantined")],
        }
        for failure_name in ("summary-state-inconsistent", "summary-input-invalid"):
            for label, nights in days.items():
                with self.subTest(failure_name, day=label):
                    refusals.clear()
                    arguments = dict(local_date=DAY, processor_version=VERSION,
                                     evidence=[evidence_of(item) for item in nights], policies=[],
                                     positions=list(POSITIONS))
                    summary_contract.build_summary = refusing(failure_name)
                    try:
                        failure = self.captured("derive", arguments)
                        self.assertEqual(refusals, [failure_name])
                        self.check_failure(failure, arguments, VIOLATED)
                        try:
                            raise ValueError(MARKER_ORIGIN)
                        except ValueError:
                            refusals.clear()
                            failure = self.captured("derive", arguments)
                        self.check_failure(failure, arguments, VIOLATED)
                    finally:
                        summary_contract.build_summary = real
                    # Restored, the same input derives normally.
                    self.derived(DAY, nights)


if __name__ == "__main__":
    unittest.main()
