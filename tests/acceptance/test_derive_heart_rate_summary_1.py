"""Acceptance tests for `derive-heart-rate-summary@1`.

Requirement numbers refer to `packs/derive-heart-rate-summary-1.spec.md`. Every Canonical Revision is produced by the
published `interpret_source_projection.interpret` with `interpret_heart_rate.PROCESSOR`, from synthetic `projection/v1`
Heart Rate records built on the positive vectors, so revision layouts are those the processor really emits. Every main
semantic fixture, generated window, and R13 body is the processor's. R5's parser-domain tests swap hand-written bodies
into processor-built revisions: the malformed bodies it refuses, and a few accepted ones (an empty list, the bounds, an
undated sample, each fraction length, a wide span). Record identities, origins, instants, values, policies, and
positions are synthetic.

Expected summaries come from a short model of R6-R11 written in this file, in plain tuples, and from this file's own
RFC 8785 encoder of the summary-contract@1 header and manifest, never from the unit's output. Marker values prove that
failures, tracebacks, and reprs carry no input.
"""

from __future__ import annotations

import collections
import collections.abc
import contextlib
import copy
import dataclasses
import functools
import hashlib
import inspect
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
from pathlib import Path

from activity_tracker_portal import duplicate_observation_contract, summary_contract
from activity_tracker_portal.derive_heart_rate_summary import (
    DERIVATION_VERSION,
    FAILURES,
    MEASURE,
    OUTCOME_KINDS,
    PROCESSOR_VERSIONS,
    RECORD_TYPE,
    SELECTION_KINDS,
    WINDOW_DAYS,
    HeartRateSummaryFailure,
    Outcome,
    RecordEvidence,
    SelectionPolicy,
    derive_heart_rate_summary,
    evidence_window,
)
from activity_tracker_portal.duplicate_observation_contract import DuplicateObservationFailure, Observation
from activity_tracker_portal.interpret_heart_rate import BPM_MAX, BPM_MIN, PROCESSOR
from activity_tracker_portal.interpret_source_projection import (
    CanonicalRevision,
    FallbackTimezonePolicy,
    ProcessingInput,
    interpret,
)
from activity_tracker_portal.summary_contract import DeliveryPosition, HealthSummary, SummaryContractFailure

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
CONTRACT = json.loads((ROOT / "governance/scopes/derive-heart-rate-summary.1.json").read_text(encoding="utf-8"))
EFFECTS = json.loads((ROOT / "packs/derive-heart-rate-summary-1.effects.json").read_text(encoding="utf-8"))
SCOPE_MAP = (ROOT / "docs/governance/scope-map.md").read_text(encoding="utf-8")
POSITIVE = json.loads((ROOT / "projection/v1/vectors/positive.json").read_text(encoding="utf-8"))["vectors"]
HEART_RATE_VECTORS = {vector["name"]: vector for vector in POSITIVE if vector["record_type"] == "heart-rate"}

V = "interpret-heart-rate@1"
SUMMARY_V1 = "summary-contract@1"
INVALID = "heart-rate-summary-input-invalid"
UNSUPPORTED = "heart-rate-summary-processor-unsupported"
PENDING = "heart-rate-summary-evidence-pending"
VIOLATED = "heart-rate-summary-invariant-violated"
STANDING_NAMES = ("contributing", "unresolved", "in-conflict", "policy-pending", "failed", "quarantined")

UTC = timezone.utc
HC = "health-connect"
KIND_B = "synthetic-kind-b"
ORIGIN_A = "org.synthetic.watch"
ORIGIN_B = "org.synthetic.phone"
ORIGIN_C = "org.synthetic.ring"
A, B, C = (HC, ORIGIN_A), (HC, ORIGIN_B), (HC, ORIGIN_C)

D = date(2026, 1, 15)
DAY = timedelta(days=1)
NS = 10**9
HOUR = 3600 * NS
EPOCH = datetime(1970, 1, 1)
LMT = datetime(2026, 1, 15, 9, tzinfo=UTC)
UTC_FALLBACK = FallbackTimezonePolicy("policy-synthetic-utc", None, "UTC")

RECEIPT = datetime(2026, 1, 16, 6, 0, 0, 250_000, tzinfo=UTC)
KOLKATA_TIME = timezone(timedelta(hours=5, minutes=30))
POSITIONS = (
    DeliveryPosition("installation-synthetic-b", 17, RECEIPT, RECEIPT + timedelta(seconds=3)),
    DeliveryPosition("installation-synthetic-a", 41, datetime(2026, 1, 16, 11, 30, tzinfo=KOLKATA_TIME),
                     datetime(2026, 1, 16, 12, 0, 0, 1, tzinfo=KOLKATA_TIME)),
)

# Markers: no failure, traceback, or repr may show them.
MARKER_RECORD = 8_314_159_265
MARKER_SELECTION = 6_271_828_182
MARKER_OUTCOME = 4_142_135_623
MARKER_POLICY = 5_772_156_649
MARKER_KIND = "synthetic-kind-marker"
MARKER_ORIGIN = "synthetic-origin-marker"
MARKER_IDENTITY = "synthetic-fallback-marker"
MARKER_INSTALLATION = "synthetic-installation-marker"
MARKER_TIME = "2026-01-15T07:35:00.314159265Z"
MARKER_VERSION = "interpret-marker@9"
MARKER_BPM = 217

# R13's limit. A reference implementation derived the 864,000-sample window in 9.9 to 16.8 s on the drafting machine
# (Apple M2, shared with other work); the limit is about 14 times the slowest of those runs.
SCALE_LIMIT_SECONDS = 240.0


# ---- Time and bytes ----

INSTANT_TEXT = re.compile(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d{3}|\d{6}|\d{9}))?Z")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def at(day: date, hour: int = 0, minute: int = 0, second: int = 0, nanos: int = 0) -> int:
    """The UTC instant `day` at the given time, in nanoseconds since the Unix epoch."""
    whole = (datetime(day.year, day.month, day.day) - EPOCH) // timedelta(seconds=1)
    return (whole + hour * 3600 + minute * 60 + second) * NS + nanos


def text_of(instant: int, digits: int | None = None) -> str:
    seconds, fraction = divmod(instant, NS)
    moment = EPOCH + timedelta(seconds=seconds)
    if digits is None:
        digits = 0 if fraction == 0 else 9
    text = (f"{moment.year:04d}-{moment.month:02d}-{moment.day:02d}"
            f"T{moment.hour:02d}:{moment.minute:02d}:{moment.second:02d}")
    if digits:
        text += "." + f"{fraction:09d}"[:digits]
    return text + "Z"


def ns_of(text: str) -> int:
    year, month, day, hour, minute, second, fraction = INSTANT_TEXT.fullmatch(text).groups()
    whole = datetime(int(year), int(month), int(day), int(hour), int(minute), int(second))
    return (whole - EPOCH) // timedelta(seconds=1) * NS + int((fraction or "").ljust(9, "0"))


def offset_seconds(text: str) -> int:
    value = int(text[1:3]) * 3600 + int(text[4:6]) * 60
    return -value if text[0] == "-" else value


def local_date_of(instant: int, offset: str) -> date:
    return (EPOCH + timedelta(seconds=instant // NS + offset_seconds(offset))).date()


def canonical(value) -> str:
    """RFC 8785 for the values a summary header, manifest, or Heart Rate body holds: no floats."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if type(value) is int:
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


def enc(value) -> bytes:
    return canonical(value).encode("utf-8")


def body_with(*samples: dict) -> bytes:
    """A Heart Rate body, written by hand in canonical form."""
    return enc({"samples": list(samples)})


# ---- Revisions through the published processor ----

BASE_PROJECTION = HEART_RATE_VECTORS["heart-rate-maximal"]["projection"]


def identity(record_id: int) -> str:
    return f"00000000-0000-4000-8000-{record_id % 10**12:012d}"


def projection(samples, start: str, end: str, start_offset: str | None, end_offset: str | None, origin: str,
               source_identity: str) -> dict:
    """A Heart Rate projection on the `heart-rate-maximal` positive vector, with this record's interval and samples."""
    built = copy.deepcopy(BASE_PROJECTION)
    built["metadata"]["id"] = source_identity
    built["metadata"]["data_origin"] = {"package_name": origin}
    record = {"start_time": start, "end_time": end,
              "samples": [{"time": time_text, "beats_per_minute": bpm} for time_text, bpm in samples]}
    if start_offset is not None:
        record["start_zone_offset"] = start_offset
    if end_offset is not None:
        record["end_zone_offset"] = end_offset
    built["record"] = record
    return built


def interpreted(data: bytes, record_id: int, fallback=(), last_modified: datetime = LMT):
    decoded = json.loads(data)
    metadata = decoded["metadata"]
    given = ProcessingInput(
        source_system_kind=HC, origin=metadata["data_origin"]["package_name"], record_type="heart-rate",
        source_identity=metadata["id"], record_id=record_id, selection_id=record_id + 500,
        evidence_id=record_id + 900, projection_sha256=sha(data), last_modified_time=last_modified,
        projection_schema_version=1, projection=data,
    )
    return interpret(given, PROCESSOR, list(fallback))


def outcome_of(result, outcome_id: int) -> Outcome:
    assert type(result) is CanonicalRevision, result
    endpoints = result.header.time
    return Outcome(outcome_id, "revision", result.processor_version, result.policy_identity,
                   endpoints.start.local_date, endpoints.end.local_date, result.body_bytes)


def rev(record_id: int, samples, *, start=None, end=None, offset: str | None = "+00:00", end_offset: str | None = None,
        origin: str = ORIGIN_A, fallback=(), outcome_id: int | None = None) -> Outcome:
    """The Canonical Revision of a series of `samples`, (instant in ns or text, bpm) pairs in source order.

    The interval defaults to the first and last sample instants. `offset` is the start offset and, unless
    `end_offset` is given, the end offset too; None leaves both out, so `fallback` attributes the dates."""
    texts = [(item if isinstance(item, str) else text_of(item), bpm) for item, bpm in samples]
    instants = [ns_of(text) for text, _ in texts]
    start = min(instants) if start is None else start
    end = max(instants) if end is None else end
    start_text = start if isinstance(start, str) else text_of(start)
    end_text = end if isinstance(end, str) else text_of(end)
    if offset is None:
        end_offset = None
    elif end_offset is None:
        end_offset = offset
    built = projection(texts, start_text, end_text, offset, end_offset, origin, identity(record_id))
    data = json.dumps(built, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return outcome_of(interpreted(data, record_id, fallback), 7000 + record_id if outcome_id is None else outcome_id)


def spanning(record_id: int, first: date, last: date | None = None, *, origin: str = ORIGIN_A, samples=None,
             outcome_id: int | None = None) -> Outcome:
    """A revision placed on the dates `first` to `last`: from `first` 00:00Z to `last` 23:59:59Z at +00:00, with one
    sample at `first` 12:00Z unless `samples` are given."""
    last = first if last is None else last
    return rev(record_id, [(at(first, 12), 70)] if samples is None else samples, start=at(first),
               end=at(last, 23, 59, 59), origin=origin, outcome_id=outcome_id)


# ---- Evidence ----

FACTS = ("revision", "failed", "failed-after-revision", "failed-after-quarantine", "quarantine", "policy-pending",
         "unmodeled", "conflict", "pending")


def usable(record_id: int, outcome: Outcome, *, origin: str = ORIGIN_A, kind: str = HC,
           selection_id: int | None = None) -> RecordEvidence:
    """A record whose current revision is usable; its last revision is that revision."""
    return RecordEvidence(record_id, record_id + 500 if selection_id is None else selection_id, kind, origin,
                          "projection", outcome, False, outcome)


def other(record_id: int, fact: str, placement: Outcome, *, origin: str = ORIGIN_A, kind: str = HC,
          policy_identity: str = "none") -> RecordEvidence:
    """A record with the processing fact `fact`, placed by its last revision `placement`."""
    selection_id = record_id + 500
    if fact == "revision":
        return usable(record_id, placement, origin=origin, kind=kind)
    if fact == "conflict":
        return RecordEvidence(record_id, selection_id, kind, origin, "conflict", None, False, placement)
    if fact == "pending":
        return RecordEvidence(record_id, selection_id, kind, origin, "projection", None, False, placement)
    if fact == "failed":
        return RecordEvidence(record_id, selection_id, kind, origin, "projection", None, True, placement)
    if fact == "failed-after-revision":
        # The earlier outcome is the last revision itself; R7 places the record by its last revision either way.
        return RecordEvidence(record_id, selection_id, kind, origin, "projection", placement, True, placement)
    outcome_kind = "quarantine" if fact in ("quarantine", "failed-after-quarantine") else fact
    outcome = Outcome(8000 + record_id, outcome_kind, V, policy_identity, None, None, None)
    return RecordEvidence(record_id, selection_id, kind, origin, "projection", outcome, fact.startswith("failed"),
                          placement)


def series(record_id: int, samples, *, origin: str = ORIGIN_A, kind: str = HC, fact: str = "revision",
           **options) -> RecordEvidence:
    """A record of one Heart Rate series with the processing fact `fact`."""
    return other(record_id, fact, rev(record_id, samples, origin=origin, **options), origin=origin, kind=kind)


def placed(record_id: int, first: date, last: date | None = None, *, fact: str = "quarantine",
           origin: str = ORIGIN_A, kind: str = HC, policy_identity: str = "none") -> RecordEvidence:
    """A record with the processing fact `fact`, placed on `first` to `last` by its last revision."""
    return other(record_id, fact, spanning(record_id, first, last, origin=origin), origin=origin, kind=kind,
                 policy_identity=policy_identity)


def policy(policy_id: int, origins, first: date | None = None, last: date | None = None) -> SelectionPolicy:
    pairs = tuple((HC, item) if isinstance(item, str) else tuple(item) for item in origins)
    return SelectionPolicy(policy_id, pairs, first, last)


def derive(evidence=(), policies=(), *, local_date: date = D, positions=POSITIONS, processor_version: str = V):
    return derive_heart_rate_summary(local_date=local_date, processor_version=processor_version, evidence=evidence,
                                     policies=policies, positions=positions)


# ---- Independent model of R6-R11, in plain tuples ----

class Expectation:
    """What R6-R11 require for one date: manifest entries, reported conditions, body, and the header policy."""

    def __init__(self, **fields) -> None:
        self.pending = False
        self.__dict__.update(fields)


Resolved = collections.namedtuple("Resolved", "instant members tie value placed_on dated undated_records")


def window_dates(day: date) -> list[date]:
    low = max(day.toordinal() - 2, 1)
    high = min(day.toordinal() + 2, date.max.toordinal())
    return [date.fromordinal(ordinal) for ordinal in range(low, high + 1)]


def span_of(record: RecordEvidence) -> tuple[date, date]:
    """A usable revision record is placed by its current revision; every other record by its last revision (R7)."""
    placing = record.outcome if is_usable(record) else record.last_revision
    return placing.first_date, placing.last_date


def is_usable(record: RecordEvidence) -> bool:
    return (record.selection_kind == "projection" and record.outcome is not None
            and record.outcome.kind == "revision" and not record.job_failed)


def body_samples(outcome: Outcome) -> list[tuple[int, int, int, date | None]]:
    samples = json.loads(outcome.body_bytes)["samples"]
    return [(index, ns_of(item["time"]), item["beats_per_minute"],
             date.fromisoformat(item["local_date"]) if "local_date" in item else None)
            for index, item in enumerate(samples)]


def model(day: date, evidence, policies, processor_version: str = V) -> Expectation:
    records = sorted(evidence, key=lambda record: record.record_id)
    policies = list(policies)
    if any(r.selection_kind == "projection" and r.outcome is None and not r.job_failed for r in records):
        return Expectation(pending=True)
    dates = window_dates(day)

    def covering(when: date):
        found = [p for p in policies if (p.first_date is None or p.first_date <= when)
                 and (p.last_date is None or when <= p.last_date)]
        assert len(found) <= 1
        return found[0] if found else None

    def on(record, when: date) -> bool:
        first, last = span_of(record)
        return first <= when <= last

    def pair(record) -> tuple[str, str]:
        return (record.source_system_kind, record.origin)

    # R6: admission date by date; only usable revision records count as available origins.
    admitted: dict[date, set[int]] = {}
    unsettled: set[date] = set()
    for when in dates:
        here = [r for r in records if on(r, when)]
        chosen = covering(when)
        if chosen is not None and len(chosen.origins) == 1:
            admitted[when] = {r.record_id for r in here if pair(r) in chosen.origins}
        elif chosen is not None:
            admitted[when] = set()
            unsettled.add(when)
        elif len({pair(r) for r in here if is_usable(r)}) <= 1:
            admitted[when] = {r.record_id for r in here}
        else:
            admitted[when] = set()
            unsettled.add(when)

    # R8: the window's observations, resolved together.
    by_id = {r.record_id: r for r in records}
    sample_dates: dict[tuple[int, int], date | None] = {}
    samples_of: dict[int, list] = {}
    observations = []
    undated = 0
    for r in records:
        if not is_usable(r):
            continue
        samples_of[r.record_id] = body_samples(r.outcome)
        for index, instant, bpm, when in samples_of[r.record_id]:
            sample_dates[(r.record_id, index)] = when
            if when is None:
                undated += 1
                keep = any(r.record_id in admitted[w] for w in dates if on(r, w))
            elif when in admitted:
                keep = r.record_id in admitted[when]
            else:
                # Dated outside the window (R8; Operator, 2026-11-28): a policy that covers the date decides, as R6
                # does; with none, the record must be admitted on at least one window date.
                outside = covering(when)
                if outside is not None:
                    keep = len(outside.origins) == 1 and pair(r) in outside.origins
                else:
                    keep = any(r.record_id in admitted[w] for w in dates)
            if keep:
                observations.append((r.record_id, index, r.source_system_kind, r.origin, instant, bpm))
    by_instant: dict[int, list] = {}
    for item in observations:
        by_instant.setdefault(item[4], []).append(item)
    resolutions = []
    for instant in sorted(by_instant):
        items = by_instant[instant]
        members = tuple(sorted((item[0], item[1]) for item in items))
        values = {item[5] for item in items}
        whens = {sample_dates[member] for member in members}
        placed_on = next(iter(whens)) if None not in whens and len(whens) == 1 else None
        resolutions.append(Resolved(instant, members, len(values) > 1, min(values) if len(values) == 1 else None,
                                    placed_on, frozenset(whens - {None}),
                                    frozenset(m[0] for m in members if sample_dates[m] is None)))

    def candidate(res: Resolved, when: date) -> bool:
        return when in res.dated or any(on(by_id[record_id], when) for record_id in res.undated_records)

    # R7 and R9: one standing per record attributed to the date.
    chosen = covering(day)
    entries, reported = [], set()
    for r in records:
        if not on(r, day) or (chosen is not None and pair(r) not in chosen.origins):
            continue
        if not is_usable(r):
            if r.selection_kind == "conflict":
                entries.append((r.record_id, r.selection_id, None, "in-conflict", None, None))
            elif r.job_failed:
                entries.append((r.record_id, r.selection_id, None, "failed", processor_version, None))
            else:
                standing = {"quarantine": "quarantined", "policy-pending": "policy-pending",
                            "unmodeled": "unresolved"}[r.outcome.kind]
                entries.append((r.record_id, r.selection_id, r.outcome.outcome_id, standing,
                                r.outcome.processor_version, r.outcome.policy_identity))
            continue
        current = (r.outcome.outcome_id, r.outcome.processor_version, r.outcome.policy_identity)
        if day in unsettled:
            entries.append((r.record_id, r.selection_id, current[0], "unresolved", *current[1:]))
            reported.add("selection-unresolved")
            continue
        mine = [res for res in resolutions if any(member[0] == r.record_id for member in res.members)]
        reasons = set()
        for res in mine:
            if res.placed_on == day and res.tie:
                reasons.add("equal-time-conflict")
            if res.placed_on is None and candidate(res, day):
                reasons.add("unallocatable-interval")
                if res.tie:
                    reasons.add("equal-time-conflict")
        attributed = (any(when == day for _, _, _, when in samples_of[r.record_id])
                      or any(res.placed_on is None and candidate(res, day) for res in mine))
        if not attributed:
            continue
        entries.append((r.record_id, r.selection_id, current[0], "unresolved" if reasons else "contributing",
                        *current[1:]))
        reported |= reasons

    # R9 and R10: the counted contributions.
    contributing = {entry[0] for entry in entries if entry[3] == "contributing"}
    counted = [res for res in resolutions if not res.tie and res.placed_on == day
               and any(member[0] in contributing for member in res.members)]
    assert bool(counted) == bool(contributing)
    body = None
    if counted:
        values = [res.value for res in counted]
        groups = [res for res in counted if len(res.members) >= 2]
        body = {
            "duplicate_group_members": sum(len(g.members) for g in groups),
            "duplicate_groups": len(groups),
            "maximum_beats_per_minute": max(values),
            "minimum_beats_per_minute": min(values),
            "sample_count": len(values),
            "sum_beats_per_minute": sum(values),
        }
        if any(len({m[0] for m in g.members if m[0] in contributing}) >= 2 for g in groups):
            reported.add("duplicate-grouped")
    return Expectation(
        entries=sorted(entries), reported=reported, body=body,
        policy=None if chosen is None else chosen.policy_id,
        observations=observations, resolutions=resolutions, unsettled=unsettled, admitted=admitted,
        counted=counted, undated=undated,
        concerning=[res for res in resolutions if res.placed_on is None and candidate(res, day)],
    )


def utc_text(moment: datetime) -> str:
    m = moment.astimezone(UTC)
    return (f"{m.year:04d}-{m.month:02d}-{m.day:02d}T{m.hour:02d}:{m.minute:02d}:{m.second:02d}"
            f".{m.microsecond:06d}Z")


def decimal(value: int | None) -> str | None:
    return None if value is None else str(value)


def model_state(counts: dict[str, int], has_value: bool) -> str:
    if has_value:
        return "partial" if any(counts[s] for s in STANDING_NAMES[1:]) else "measured"
    if not any(counts.values()):
        return "missing"
    for standing in ("failed", "quarantined", "policy-pending"):
        if counts[standing]:
            return standing
    return "unresolved"


def expected_bytes(expect: Expectation, day: date, positions, processor_version: str = V):
    """The header, manifest, and body bytes summary-contract@1 lays out for the model's facts."""
    manifest = enc({"contract_version": SUMMARY_V1, "evidence": [
        {"record_id": decimal(e[0]), "selection_id": decimal(e[1]), "outcome_id": decimal(e[2]), "standing": e[3],
         "processor_version": e[4], "policy_identity": e[5]} for e in expect.entries]})
    counts = {s: sum(1 for e in expect.entries if e[3] == s) for s in STANDING_NAMES}
    body = None if expect.body is None else enc(expect.body)
    conditions = set(expect.reported)
    if counts["in-conflict"]:
        conditions.add("source-conflict")
    if any(e[3] == "contributing" and e[5] != "none" for e in expect.entries):
        conditions.add("inferred-attribution")
    header = enc({
        "contract_version": SUMMARY_V1,
        "derivation_version": "derive-heart-rate-summary@1",
        "measure": "heart-rate-summary",
        "record_type": "heart-rate",
        "local_date": day.isoformat(),
        "processor_version": processor_version,
        "source_selection_policy": decimal(expect.policy),
        "fallback_timezone_identities": sorted({e[5] for e in expect.entries if e[5] not in (None, "none")}),
        "primary_state": model_state(counts, body is not None),
        "evidence_conditions": sorted(conditions),
        "coverage": counts,
        "watermark": {"evidence_set_sha256": sha(manifest),
                      "positions": [{"installation_id": p.installation_id, "sequence": decimal(p.sequence),
                                     "receipt_time": utc_text(p.receipt_time),
                                     "processed_at": utc_text(p.processed_at)}
                                    for p in sorted(positions, key=lambda p: p.installation_id)]},
        "body_sha256": None if body is None else sha(body),
    })
    return header, manifest, body


# ---- Reading results ----

def manifest_of(result: HealthSummary) -> dict[int, dict]:
    return {int(e["record_id"]): e for e in json.loads(result.evidence_bytes)["evidence"]}


def standings(result: HealthSummary) -> dict[int, str]:
    return {record_id: e["standing"] for record_id, e in manifest_of(result).items()}


def body_of(result: HealthSummary) -> dict | None:
    return None if result.body_bytes is None else json.loads(result.body_bytes)


def value_of(result: HealthSummary) -> tuple | None:
    """(count, sum, minimum, maximum) of the body, or None."""
    body = body_of(result)
    if body is None:
        return None
    return (body["sample_count"], body["sum_beats_per_minute"], body["minimum_beats_per_minute"],
            body["maximum_beats_per_minute"])


def groups_of(result: HealthSummary) -> tuple[int, int]:
    body = body_of(result)
    return (body["duplicate_groups"], body["duplicate_group_members"])


# ---- Seeded windows ----

OFFSETS = ("-10:00", "-08:00", "+00:00", "+05:00", "+13:00")
GENERATED_FACTS = ("revision",) * 13 + ("failed", "failed-after-revision", "failed-after-quarantine", "quarantine",
                                        "quarantine", "policy-pending", "unmodeled", "unmodeled", "conflict",
                                        "conflict")


def generated_window(seed: int, *, fallback: bool = True) -> tuple[list[RecordEvidence], list[SelectionPolicy]]:
    """A seeded window around D: several origins and offsets, intervals across midnight, offsets that disagree on a
    date, instants shared across records and dates, including samples dated outside the window, policies, and every
    processing fact."""
    rng = random.Random(seed)
    low, high = D - 2 * DAY, D + 2 * DAY
    origins = [A, B, C] + ([(KIND_B, ORIGIN_A)] if rng.random() < 0.3 else [])
    origins = origins[:rng.choice((1, 1, 2, 2, 3, 4))]
    shared = []
    for k in range(-1, 3):
        midnight = at(D + k * DAY)
        shared += [midnight + rng.randrange(-6, 6) * HOUR + rng.randrange(2) * NS for _ in range(3)]
        shared.append(midnight + 12 * HOUR + rng.randrange(2) * NS)
    # Instants on D-3 and D+3, so samples dated outside the window meet undated and dated ones inside it.
    shared += [at(D + k * DAY) + rng.randrange(-4, 5) * HOUR for k in (-2, 3) for _ in range(3)]
    shared = sorted(set(shared))
    bpms = rng.sample((58, 60, 61, 72, 73, 140), rng.randrange(2, 4))
    # Each shared instant has a usual value, so equal readings group more often than they tie.
    usual = {instant: rng.choice(bpms) for instant in shared}
    records = []
    count = rng.randrange(3, 13)
    for record_id in rng.sample(range(1, 400), count):
        pair = rng.choice(origins)
        no_offsets = fallback and rng.random() < 0.1
        start_offset = "+00:00" if no_offsets else rng.choice(OFFSETS)
        end_offset = start_offset
        edge = rng.random()
        if not no_offsets and (rng.random() < 0.25 or 0.25 <= edge < 0.35):
            end_offset = rng.choice([o for o in OFFSETS if offset_seconds(o) > offset_seconds(start_offset)]
                                    or [start_offset])
        while True:
            if edge < 0.15:
                # Straddles the window's last date.
                start = at(D + 2 * DAY) + rng.randrange(0, 20) * HOUR + rng.randrange(3600) * NS
                end = start + rng.choice((23, 30, 47)) * HOUR
            elif edge < 0.25:
                # Straddles the window's first date.
                start = at(D - 4 * DAY) + rng.randrange(0, 24) * HOUR + rng.randrange(3600) * NS
                end = start + rng.choice((30, 47, 60)) * HOUR
            elif edge < 0.35:
                # From D past D+3, with offsets that disagree: undated samples meet samples dated outside the window.
                start = at(D) + rng.randrange(0, 20) * HOUR + rng.randrange(3600) * NS
                end = start + rng.choice((60, 71, 80)) * HOUR
            else:
                start = at(D) + rng.randrange(-40, 34) * HOUR + rng.randrange(3600) * NS
                end = start + rng.choice((0, 1, 2, 3, 5, 8, 11, 23, 30, 47, 71)) * HOUR + rng.randrange(3600) * NS
            first, last = local_date_of(start, start_offset), local_date_of(end, end_offset)
            if first <= high and last >= low:
                break
        candidates = [s for s in shared if start <= s <= end]
        samples = []
        for _ in range(rng.randrange(0, 9)):
            instant = rng.choice(candidates) if candidates and rng.random() < 0.75 else rng.randrange(start, end + 1)
            samples.append((instant, usual[instant] if instant in usual and rng.random() < 0.8 else rng.choice(bpms)))
        if samples and rng.random() < 0.2:
            instant, _ = rng.choice(samples)
            samples.append((instant, rng.choice(bpms)))
        outcome = rev(record_id, samples, start=start, end=end, offset=None if no_offsets else start_offset,
                      end_offset=end_offset, origin=pair[1], fallback=(UTC_FALLBACK,) if no_offsets else ())
        fact = rng.choice(GENERATED_FACTS)
        identity_text = rng.choice(("none", "none", "policy-synthetic-utc"))
        records.append(other(record_id, fact, outcome, origin=pair[1], kind=pair[0], policy_identity=identity_text))
    if rng.random() < 0.08:
        victim = rng.randrange(len(records))
        records[victim] = dataclasses.replace(records[victim], selection_kind="projection", outcome=None,
                                              job_failed=False)
    # Policies: per date none, one origin, or a combination, merged into runs; outer runs may extend or open.
    choices = []
    for _ in range(5):
        roll = rng.random()
        if roll < 0.45:
            choices.append(None)
        elif roll < 0.8:
            choices.append((rng.choice(origins),))
        else:
            choices.append(tuple(rng.sample(origins, min(2, len(origins)))))
    policies = []
    ids = iter(rng.sample(range(1, 10**6), 5))
    position = 0
    while position < 5:
        length = 1
        while position + length < 5 and choices[position + length] == choices[position] and rng.random() < 0.7:
            length += 1
        if choices[position] is not None:
            first = low + position * DAY
            last = first + (length - 1) * DAY
            if position == 0 and rng.random() < 0.5:
                first = rng.choice((None, first - 3 * DAY))
            if position + length == 5 and rng.random() < 0.5:
                last = rng.choice((None, last + 2 * DAY))
            policies.append(SelectionPolicy(next(ids), choices[position], first, last))
        position += length
    return records, policies


@functools.cache
def generated_windows() -> tuple[tuple[list[RecordEvidence], list[SelectionPolicy]], ...]:
    # Built once per process: every value in them is frozen, and no test changes the lists.
    return tuple(generated_window(seed) for seed in range(120))


# ---- Scenarios shared by several tests ----

def cross_date_window(*, tie: bool = False, travel: bool = False):
    """One instant, D 21:00Z, on two local dates.

    Default: origin A at +00:00 writes it on D, origin B at +05:00 writes it on D+1, and policies select A on D and B
    on D+1. With `travel`, one origin writes both series, the first spanning D and D+1, and no policy applies."""
    if travel:
        first = series(1, [(at(D, 10), 60), (at(D, 21), 72)], end=at(D + DAY, 0, 30))
        second = series(2, [(at(D, 21), 73 if tie else 72), (at(D, 22), 90)], start=at(D, 20), offset="+05:00")
        return [first, second, series(4, [(at(D, 9), 66)])], []
    first = series(1, [(at(D, 10), 60), (at(D, 21), 72)])
    second = series(2, [(at(D, 21), 73 if tie else 72), (at(D, 22), 90)], offset="+05:00", origin=ORIGIN_B)
    return [first, second, series(4, [(at(D, 9), 66)])], [policy(10, [ORIGIN_A], D - 2 * DAY, D),
                                                         policy(11, [ORIGIN_B], D + DAY, D + 2 * DAY)]


def undated_series(record_id: int = 1, origin: str = ORIGIN_A) -> RecordEvidence:
    """Span D-1 to D+1: start D-1 12:00Z at +00:00, end D+1 01:00Z at +03:00. Samples at D-1 13:00Z and D 10:00Z are
    dated D-1 and D; the sample at D 22:30Z falls on D under the start offset and on D+1 under the end offset, so it
    is undated."""
    return series(record_id, [(at(D - DAY, 13), 65), (at(D, 10), 70), (at(D, 22, 30), 75)],
                  start=at(D - DAY, 12), end=at(D + DAY, 1), offset="+00:00", end_offset="+03:00", origin=origin)


def rich_window():
    """Groups, ties, undated samples, a cross-date group, policies, and each processing fact."""
    evidence = [
        series(1, [(at(D, 8), 72), (at(D, 9), 80), (at(D, 21), 64)]),
        series(2, [(at(D, 8), 72), (at(D, 10, 30), 90)]),
        series(3, [(at(D, 11), 61), (at(D, 11), 62)]),
        undated_series(4),
        series(5, [(at(D, 21), 64), (at(D, 22), 70)], offset="+05:00", origin=ORIGIN_B),
        placed(6, D, fact="failed"),
        placed(7, D - DAY, D, fact="quarantine", policy_identity="policy-synthetic-q"),
        placed(8, D, fact="unmodeled"),
        placed(9, D, fact="conflict"),
        placed(10, D, D + DAY, fact="policy-pending"),
        placed(11, D, origin=ORIGIN_C, fact="revision"),
    ]
    return evidence, [policy(20, [ORIGIN_A], D - 2 * DAY, D), policy(21, [ORIGIN_B], D + DAY, None)]


def scenario_inputs() -> dict:
    """Valid windows and refusals for the cross-process and purity tests. Explicit offsets only, so building them
    reads no time-zone data."""
    valid = [(D, *rich_window()), (D, *cross_date_window()), (D, *cross_date_window(tie=True, travel=True)),
             (D + DAY, *cross_date_window(travel=True)), (D, [undated_series(), series(2, [(at(D, 22, 30), 75)])], [])]
    for seed in range(400, 412):
        evidence, policies = generated_window(seed, fallback=False)
        if not model(D, evidence, policies).pending:
            valid.append((D, evidence, policies))
    good = series(1, [(at(D, 8), 72)])
    refused = [
        {"evidence": [dataclasses.replace(good, record_id=True)]},
        {"evidence": [usable(1, dataclasses.replace(good.outcome, body_bytes=b'{"samples": []}'))]},
        {"evidence": [good, placed(2, D, fact="pending")]},
        {"evidence": [good], "positions": ()},
        {"evidence": [good], "policies": [policy(3, [ORIGIN_A], D, D), policy(4, [ORIGIN_B], D, None)]},
        {"evidence": [], "processor_version": "interpret-heart-rate@2"},
        {"evidence": [good], "local_date": datetime(2026, 1, 15)},
    ]
    return {"valid": valid, "refused": refused, "defect": [good, series(2, [(at(D, 8), 72)])]}


def scenario_text(scenarios: dict) -> str:
    """Every scenario derived, rendered as text for comparison across processes."""
    out = []
    for day, evidence, policies in scenarios["valid"]:
        # A frozenset's iteration order follows the hash seed.
        result = derive(frozenset(evidence), frozenset(policies), local_date=day, positions=frozenset(POSITIONS))
        out.append([result.header_bytes.decode(), result.evidence_bytes.decode(),
                    None if result.body_bytes is None else result.body_bytes.decode(), result.summary_sha256])
    for arguments in scenarios["refused"]:
        try:
            derive(**arguments)
            out.append("no failure")
        except HeartRateSummaryFailure as failure:
            out.append(list(failure.args))
    with refusing("resolve"):
        try:
            derive(scenarios["defect"])
            out.append("no failure")
        except HeartRateSummaryFailure as failure:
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


# ---- Stand-ins for the published dependencies (R12, R14) ----

@contextlib.contextmanager
def refusing(name: str, failure: str | None = None):
    """Replace `summary_contract.build_summary` or `duplicate_observation_contract.resolve` with a refusing stand-in.

    The `build_summary` stand-in delegates a call that builds an empty summary with no body, as a check of the
    caller's positions may, and refuses the first other call. The `resolve` stand-in refuses its first call."""
    module = summary_contract if name == "build_summary" else duplicate_observation_contract
    original = getattr(module, name)
    calls = []

    def stand_in(*args, **kwargs):
        if name == "build_summary":
            evidence = list(kwargs.get("evidence", ()))
            kwargs["evidence"] = evidence
            if not evidence and kwargs.get("body") is None and not calls:
                return original(*args, **kwargs)
            calls.append("refused")
            raise SummaryContractFailure(failure or "summary-state-inconsistent")
        calls.append("refused")
        raise DuplicateObservationFailure(failure or "duplicate-observation-input-invalid")

    setattr(module, name, stand_in)
    try:
        yield calls
    finally:
        setattr(module, name, original)


@contextlib.contextmanager
def spying(name: str):
    """Record each call to `summary_contract.build_summary` or `duplicate_observation_contract.resolve`."""
    module = summary_contract if name == "build_summary" else duplicate_observation_contract
    original = getattr(module, name)
    calls = []

    def spy(*args, **kwargs):
        if name == "resolve":
            items = list(args[0] if args else kwargs["observations"])
            result = original(items)
            calls.append((items, result))
        else:
            kwargs = dict(kwargs)
            for key in ("evidence", "reported_conditions", "positions"):
                if key in kwargs:
                    kwargs[key] = list(kwargs[key])
            result = original(*args, **kwargs)
            calls.append((kwargs, result))
        return result

    setattr(module, name, spy)
    try:
        yield calls
    finally:
        setattr(module, name, original)


# ---- Health-data-free failures (R14) ----

def marker_texts() -> tuple[str, ...]:
    texts = {MARKER_KIND, MARKER_ORIGIN, MARKER_IDENTITY, MARKER_INSTALLATION, MARKER_TIME, MARKER_VERSION,
             MARKER_TIME[11:-1], str(ns_of(MARKER_TIME)), str(MARKER_SELECTION), str(MARKER_OUTCOME),
             str(MARKER_POLICY), str(MARKER_SELECTION + 1)}
    texts.update(str(MARKER_RECORD + k) for k in range(4))
    return tuple(sorted(texts))


def marker_window() -> dict:
    """Valid arguments carrying every marker, built fresh: a Duplicate Group, a Quarantine, a policy, a position."""
    def marked(record_id: int, samples) -> RecordEvidence:
        outcome = rev(record_id, samples, outcome_id=MARKER_OUTCOME + record_id - MARKER_RECORD)
        outcome = dataclasses.replace(outcome, policy_identity=MARKER_IDENTITY)
        return RecordEvidence(record_id, MARKER_SELECTION + record_id - MARKER_RECORD, MARKER_KIND, MARKER_ORIGIN,
                              "projection", outcome, False, outcome)

    first = marked(MARKER_RECORD, [(MARKER_TIME, MARKER_BPM), (at(D, 7, 40), 75)])
    second = marked(MARKER_RECORD + 1, [(MARKER_TIME, MARKER_BPM)])
    quarantined = RecordEvidence(
        MARKER_RECORD + 2, MARKER_SELECTION + 2, MARKER_KIND, MARKER_ORIGIN, "projection",
        Outcome(MARKER_OUTCOME + 2, "quarantine", V, MARKER_IDENTITY, None, None, None), False, first.outcome)
    receipt = datetime(2026, 1, 16, 6, tzinfo=UTC)
    return {
        "evidence": [first, second, quarantined],
        "policies": [SelectionPolicy(MARKER_POLICY, ((MARKER_KIND, MARKER_ORIGIN),), D - DAY, None)],
        "positions": [DeliveryPosition(MARKER_INSTALLATION, MARKER_SELECTION + 1, receipt, receipt + DAY)],
        "local_date": date(2026, 1, 15),
    }


def failure_cases() -> list[tuple[str, str, dict, str | None]]:
    """Each refused call among marker arguments: (name, failure, arguments, stand-in or None). Built fresh."""
    def window(**changes) -> dict:
        arguments = marker_window()
        arguments.update(changes)
        return arguments

    base = marker_window()
    first, second, quarantined = base["evidence"]
    marker_body = first.outcome.body_bytes

    def with_first(record) -> dict:
        return window(evidence=[record, second, quarantined])

    def with_body(body: bytes) -> dict:
        outcome = dataclasses.replace(first.outcome, body_bytes=body)
        return with_first(dataclasses.replace(first, outcome=outcome, last_revision=outcome))

    receipt = datetime(2026, 1, 16, 6, tzinfo=UTC)
    return [
        ("bool record identity", INVALID, with_first(dataclasses.replace(first, record_id=True)), None),
        ("origin as bytes", INVALID, with_first(dataclasses.replace(first, origin=MARKER_ORIGIN.encode())), None),
        ("non-evidence element", INVALID, window(evidence=[dataclasses.astuple(first), second]), None),
        ("duck-typed element", INVALID,
         window(evidence=[types.SimpleNamespace(**{f.name: getattr(first, f.name) for f in dataclasses.fields(first)}),
                          second]), None),
        ("outcome shape", INVALID,
         with_first(dataclasses.replace(first, outcome=dataclasses.replace(first.outcome, first_date=None))), None),
        ("beats per minute out of range", INVALID, with_body(marker_body.replace(b'"beats_per_minute":217',
                                                                                 b'"beats_per_minute":301')), None),
        ("non-canonical body", INVALID, with_body(marker_body.replace(b'{"samples":[', b'{"samples": [')), None),
        ("sample date outside its span", INVALID, with_body(marker_body.replace(b"2026-01-15", b"2026-01-17")), None),
        ("repeated record", INVALID, window(evidence=[first, dataclasses.replace(first, selection_id=7), second]),
         None),
        ("record outside the window", INVALID,
         window(evidence=[first, second, dataclasses.replace(
             quarantined, last_revision=dataclasses.replace(first.outcome, first_date=D + 5 * DAY,
                                                            last_date=D + 5 * DAY))]), None),
        ("overlapping policies", INVALID,
         window(policies=base["policies"] + [SelectionPolicy(MARKER_POLICY + 1, ((MARKER_KIND, MARKER_ORIGIN),), D,
                                                             D)]), None),
        ("repeated policy origin", INVALID,
         window(policies=[SelectionPolicy(MARKER_POLICY, ((MARKER_KIND, MARKER_ORIGIN),) * 2, D, D)]), None),
        ("local date as datetime", INVALID, window(local_date=datetime(2026, 1, 15, 7, 35)), None),
        ("positions out of order", INVALID,
         window(positions=[DeliveryPosition(MARKER_INSTALLATION, MARKER_SELECTION + 1, receipt, receipt - DAY)]),
         None),
        ("no positions", INVALID, window(positions=[]), None),
        ("mixed processor versions", INVALID,
         with_first(dataclasses.replace(first, outcome=dataclasses.replace(first.outcome,
                                                                           processor_version=MARKER_VERSION))), None),
        ("non-iterable evidence", INVALID, window(evidence=first), None),
        ("unsupported processor", UNSUPPORTED,
         window(evidence=[dataclasses.replace(quarantined, outcome=dataclasses.replace(
             quarantined.outcome, processor_version=MARKER_VERSION), last_revision=dataclasses.replace(
             first.outcome, processor_version=MARKER_VERSION))], processor_version=MARKER_VERSION), None),
        ("evidence pending", PENDING,
         window(evidence=[first, second, dataclasses.replace(quarantined, outcome=None)]), None),
        ("summary_contract refuses", VIOLATED, window(), "build_summary"),
        ("duplicate_observation_contract refuses", VIOLATED, window(), "resolve"),
    ]


def window_failure_cases() -> list[tuple[str, str, dict, str]]:
    """Each refused call of evidence_window among marker evidence, built fresh."""
    def window(local_date, evidence) -> dict:
        return {"local_date": local_date, "evidence": evidence}

    def marked() -> list:
        return marker_window()["evidence"]

    first = marked()[0]
    return [
        ("window: local date as datetime", INVALID, window(datetime(2026, 1, 15, 7, 35), marked()), "evidence_window"),
        ("window: record identity 0", INVALID,
         window(date(2026, 1, 15), [dataclasses.replace(first, record_id=0)] + marked()[1:]), "evidence_window"),
        ("window: origin as bytes", INVALID,
         window(date(2026, 1, 15), marked() + [dataclasses.replace(first, origin=MARKER_ORIGIN.encode())]),
         "evidence_window"),
        ("window: non-evidence element", INVALID, window(date(2026, 1, 15), [dataclasses.astuple(first)] + marked()),
         "evidence_window"),
        ("window: non-iterable evidence", INVALID, window(date(2026, 1, 15), first), "evidence_window"),
    ]


def referents(value) -> list:
    """The objects `value` holds, for the kinds of holder the walker can open (R14).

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


# Strings the unit's own constants may share with the input by interning; holding one says nothing about the input.
SHARED_TEXT = frozenset(OUTCOME_KINDS + SELECTION_KINDS + ("none", HC, V))


def input_objects(arguments: dict) -> set[int]:
    """Identities of the arguments, their elements, and the non-trivial values inside them."""
    objects = []

    def add(value, depth: int = 0) -> None:
        if value is None or isinstance(value, (bool, type)) or (type(value) is int and -5 <= value <= 256):
            return
        if isinstance(value, str) and value in SHARED_TEXT:
            return
        objects.append(value)
        if depth > 6:
            return
        if isinstance(value, (list, tuple, set, frozenset)):
            for item in value:
                add(item, depth + 1)
        elif dataclasses.is_dataclass(value) and not isinstance(value, type):
            for f in dataclasses.fields(value):
                add(getattr(value, f.name), depth + 1)
        elif isinstance(value, types.SimpleNamespace):
            for item in vars(value).values():
                add(item, depth + 1)

    for name, value in arguments.items():
        if name != "processor_version" or value == MARKER_VERSION:
            add(value)
    return {id(item) for item in objects}


# ---- Checks ----

class Checks(unittest.TestCase):
    maxDiff = None

    def check_summary(self, result, expect: Expectation, day: date, positions, processor_version: str = V) -> None:
        self.assertIs(type(result), HealthSummary)
        header, manifest, body = expected_bytes(expect, day, positions, processor_version)
        self.assertEqual(result.evidence_bytes.decode(), manifest.decode())
        self.assertEqual(result.body_bytes, body)
        self.assertEqual(result.header_bytes.decode(), header.decode())
        self.assertEqual(result.summary_sha256, sha(header))
        self.assertEqual(summary_contract.decode_summary(result.header_bytes, result.evidence_bytes,
                                                         result.body_bytes), result)

    def derived(self, evidence, policies=(), *, local_date: date = D, positions=POSITIONS, given_evidence=None,
                given_policies=None, given_positions=None) -> HealthSummary:
        """Derive, check the whole summary against the model and the encoder, and return it."""
        evidence, policies, positions = list(evidence), list(policies), list(positions)
        expect = model(local_date, evidence, policies)
        self.assertFalse(expect.pending, "the model expects evidence-pending")
        result = derive(evidence if given_evidence is None else given_evidence,
                        policies if given_policies is None else given_policies, local_date=local_date,
                        positions=positions if given_positions is None else given_positions)
        self.check_summary(result, expect, local_date, positions)
        return result

    def refused(self, failure: str, evidence=(), policies=(), **arguments) -> None:
        with self.assertRaises(HeartRateSummaryFailure) as caught:
            derive(evidence, policies, **arguments)
        self.assertIs(type(caught.exception), HeartRateSummaryFailure)
        self.assertEqual(caught.exception.args, (failure,))
        self.assertEqual(caught.exception.failure, failure)

    def window_refused(self, **arguments) -> None:
        with self.assertRaises(HeartRateSummaryFailure) as caught:
            evidence_window(**arguments)
        self.assertIs(type(caught.exception), HeartRateSummaryFailure)
        self.assertEqual(caught.exception.args, (INVALID,))

    def assert_marker_free(self, text: str) -> None:
        for marker in marker_texts():
            self.assertNotIn(marker, text)


def valid_window():
    """A usable record, a quarantined one, a failed one with its earlier revision, a conflict, and a policy."""
    return [
        series(1, [(at(D, 8), 72), (at(D, 9), 75)]),
        placed(2, D - DAY, D, fact="quarantine"),
        placed(3, D, fact="failed-after-revision"),
        placed(4, D + DAY, fact="conflict"),
    ], [policy(10, [ORIGIN_A], D - 2 * DAY, D + 2 * DAY)]


# ---- R1 ----

class R1GovernedScopeContract(unittest.TestCase):
    def test_contract_shape_and_dependencies(self) -> None:
        self.assertEqual((CONTRACT["contract_schema"], CONTRACT["scope"], CONTRACT["version"], CONTRACT["kind"]),
                         (1, "derive-heart-rate-summary", "1", "leaf"))
        self.assertEqual(CONTRACT["dependencies"], [{"scope": "summary-contract", "version": "1"},
                                                    {"scope": "duplicate-observation-contract", "version": "1"},
                                                    {"scope": "interpret-heart-rate", "version": "1"}])
        self.assertEqual([(item["name"], item["outcome"]) for item in CONTRACT["named_failures"]],
                         [(INVALID, "invariant-refusal"), (UNSUPPORTED, "refusal"), (PENDING, "retryable"),
                          (VIOLATED, "invariant-refusal")])
        self.assertEqual([item["name"] for item in CONTRACT["inputs"]],
                         ["local_date", "processor_version", "heart_rate_evidence", "source_selection_policies",
                          "watermark_positions"])
        self.assertEqual({item["mode"] for item in CONTRACT["inputs"]}, {"pure"})
        self.assertEqual(CONTRACT["observable_effects"], [])
        oracle = CONTRACT["acceptance_oracle"]
        self.assertEqual(oracle["specification"], "packs/derive-heart-rate-summary-1.spec.md")
        self.assertEqual(oracle["executable_tests"], {"python": "tests/acceptance/test_derive_heart_rate_summary_1.py"})
        self.assertEqual(oracle["runner"], "tests/acceptance/run_derive_heart_rate_summary_1.sh")
        self.assertEqual(oracle["languages"], ["python"])

    def test_effects_declaration_is_empty(self) -> None:
        self.assertEqual(EFFECTS, {"effects_format": 1, "effects": []})

    def test_scope_map_row_does_not_contradict_contract(self) -> None:
        row = next(line for line in SCOPE_MAP.splitlines() if line.startswith("| `derive-heart-rate-summary` |"))
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        self.assertEqual(cells[1], "leaf")
        self.assertEqual(set(re.findall(r"`([a-z0-9-]+)`", cells[-1])),
                         {item["scope"] for item in CONTRACT["dependencies"]})
        self.assertIn("without interpolation", row)
        # Decision 11: exact sums, counts, minima, and maxima, from which the mean follows.
        for words in ("exact aggregate sum", "usable sample count", "minimum, and maximum"):
            self.assertIn(words, cells[4])
        # Decision 14: a combining policy leaves the day selection-unresolved.
        self.assertIn("selection-unresolved", cells[4])


# ---- R2 ----

class R2PureDeterministicOrderIndependent(Checks):
    def test_result_ignores_input_order(self) -> None:
        windows = [rich_window(), cross_date_window(), cross_date_window(tie=True, travel=True)]
        windows += [w for w in generated_windows()[:24] if not model(D, *w).pending][:8]
        for number, (evidence, policies) in enumerate(windows):
            with self.subTest(window=number):
                first = self.derived(evidence, policies)
                rng = random.Random(number)
                for _ in range(6):
                    shuffled, reordered, moved = list(evidence), list(policies), list(POSITIONS)
                    rng.shuffle(shuffled)
                    rng.shuffle(reordered)
                    rng.shuffle(moved)
                    result = derive(shuffled, reordered, positions=moved)
                    self.assertEqual(result, first)
                    self.assertEqual((result.header_bytes, result.evidence_bytes, result.body_bytes),
                                     (first.header_bytes, first.evidence_bytes, first.body_bytes))
                # Any iterable, including one-shot iterators, for each argument.
                for given in (tuple(evidence), iter(evidence), (item for item in evidence), frozenset(evidence),
                              list(reversed(evidence))):
                    self.assertEqual(derive(given, iter(policies), positions=iter(POSITIONS)), first)
                copies = [dataclasses.replace(item) for item in evidence]
                self.assertEqual(derive(copies, tuple(policies), positions=tuple(POSITIONS)), first)

    def test_result_ignores_hash_seed_and_host_timezone(self) -> None:
        expected = scenario_text(scenario_inputs())
        code = "import test_derive_heart_rate_summary_1 as t; print(t.scenario_text(t.scenario_inputs()))"
        for settings in (
            {"TZ": "America/Los_Angeles", "LC_ALL": "C", "LANG": "C", "PYTHONHASHSEED": "1"},
            {"TZ": "Asia/Kolkata", "LC_ALL": "en_US.UTF-8", "LANG": "en_US.UTF-8", "PYTHONHASHSEED": "2"},
            {"TZ": "Pacific/Chatham", "LC_ALL": "de_DE.UTF-8", "LANG": "de_DE.UTF-8", "PYTHONHASHSEED": "3"},
        ):
            with self.subTest(**settings):
                stdout, _ = run_python(code, settings)
                self.assertEqual(stdout.strip().splitlines()[-1], expected)

    def test_derive_reads_no_clock_or_io(self) -> None:
        scenario_text(scenario_inputs())
        code = r"""
import json, os, sys, time, logging, zoneinfo
# Modules an implementation commonly needs are imported first, and the published dependencies.
import hashlib, re, decimal, fractions, dataclasses, typing, collections, functools, itertools, math, unicodedata
import copy, enum, struct, base64, datetime, string, operator, bisect, heapq, io, traceback, types, inspect
import contextlib, pathlib, sqlite3, shutil, importlib.resources, collections.abc, numbers, codecs, unittest
import locale, calendar, _strptime, json.decoder, json.encoder, binascii, textwrap, weakref, array, ipaddress
import random, signal, subprocess, statistics
import activity_tracker_portal.summary_contract
import activity_tracker_portal.duplicate_observation_contract
import activity_tracker_portal.interpret_heart_rate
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
import activity_tracker_portal.derive_heart_rate_summary as module
import test_derive_heart_rate_summary_1 as t
# The scenarios are built through the published processor before the calls begin.
scenarios = t.scenario_inputs()
# Both the text mapping and, where the platform has one, the bytes mapping are guarded, so os.getenv and
# os.getenvb are covered too.
original = os.environ
os.environ = Environ(original)
original_bytes = os.environb if os.supports_bytes_environ else None
if original_bytes is not None:
    os.environb = Environ(original_bytes)
phase[0] = "calls"
first = t.scenario_text(scenarios)
second = t.scenario_text(scenarios)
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
        for number, (evidence, policies) in enumerate([rich_window(), cross_date_window(travel=True)]):
            with self.subTest(window=number):
                # Given out of every order the unit might sort them into, so sorting in place would show.
                given_evidence = sorted(evidence, key=lambda item: -item.record_id)
                given_policies = sorted(policies, key=lambda item: -item.policy_id)
                given_positions = sorted(POSITIONS, key=lambda item: item.sequence)
                before = [[(id(item), repr(dataclasses.astuple(item))) for item in items]
                          for items in (given_evidence, given_policies, given_positions)]
                self.derived(evidence, policies, given_evidence=given_evidence, given_policies=given_policies,
                             given_positions=given_positions)
                after = [[(id(item), repr(dataclasses.astuple(item))) for item in items]
                         for items in (given_evidence, given_policies, given_positions)]
                self.assertEqual(after, before)
        # Refusals leave the input unchanged too.
        evidence, policies = valid_window()
        given = [placed(9, D, fact="pending")] + list(reversed(evidence))
        before = [(id(item), repr(dataclasses.astuple(item))) for item in given]
        self.refused(PENDING, given, policies)
        self.assertEqual([(id(item), repr(dataclasses.astuple(item))) for item in given], before)

    def test_values_are_frozen(self) -> None:
        outcome = Outcome(1, "revision", V, "none", D, D, b'{"samples":[]}')
        values = (
            outcome,
            RecordEvidence(1, 2, HC, ORIGIN_A, "projection", outcome, False, outcome),
            SelectionPolicy(3, (A,), D, None),
        )
        expected_fields = {
            Outcome: ["outcome_id", "kind", "processor_version", "policy_identity", "first_date", "last_date",
                      "body_bytes"],
            RecordEvidence: ["record_id", "selection_id", "source_system_kind", "origin", "selection_kind", "outcome",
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
                # Every field is required, and the values do not check their fields: the operations do (settles).
                with self.assertRaises(TypeError):
                    type(value)()
                odd = type(value)(*([None] * len(names)))
                self.assertEqual([getattr(odd, name) for name in names], [None] * len(names))
        self.assertTrue(issubclass(HeartRateSummaryFailure, Exception))
        failure = HeartRateSummaryFailure(INVALID)
        self.assertEqual((failure.args, failure.failure), ((INVALID,), INVALID))


# ---- R3 ----

class R3Constants(unittest.TestCase):
    def test_constants_are_exact(self) -> None:
        self.assertEqual(DERIVATION_VERSION, "derive-heart-rate-summary@1")
        self.assertEqual((MEASURE, RECORD_TYPE), ("heart-rate-summary", "heart-rate"))
        self.assertEqual(PROCESSOR_VERSIONS, ("interpret-heart-rate@1",))
        self.assertEqual(WINDOW_DAYS, 2)
        self.assertEqual(OUTCOME_KINDS, ("revision", "policy-pending", "quarantine", "unmodeled"))
        self.assertEqual(SELECTION_KINDS, ("projection", "conflict"))
        self.assertEqual(FAILURES, (INVALID, UNSUPPORTED, PENDING, VIOLATED))
        for value in (DERIVATION_VERSION, MEASURE, RECORD_TYPE):
            self.assertIs(type(value), str)
        self.assertIs(type(WINDOW_DAYS), int)
        for value in (PROCESSOR_VERSIONS, OUTCOME_KINDS, SELECTION_KINDS, FAILURES):
            self.assertIs(type(value), tuple)
            self.assertTrue(all(type(item) is str for item in value))
        self.assertIn(RECORD_TYPE, summary_contract.MEASURES[MEASURE])
        self.assertEqual(PROCESSOR_VERSIONS, (PROCESSOR.processor_version,))


# ---- R4 ----

class R4InputValidation(Checks):
    def test_each_field_domain_is_checked(self) -> None:
        evidence, policies = valid_window()
        self.derived(evidence, policies)
        usable_record, quarantined = evidence[0], evidence[1]
        record_bad = {
            "record_id": (0, -1, True, False, 1.0, "1", None),
            "selection_id": (0, -1, True, 501.0, "501", None),
            "source_system_kind": ("", None, HC.encode(), 1, (HC,)),
            "origin": ("", None, ORIGIN_A.encode(), 1, (ORIGIN_A,)),
            "selection_kind": ("Projection", "", None, "revision", ("projection",)),
            "outcome": ("revision", dataclasses.astuple(usable_record.outcome), usable_record),
            "job_failed": (0, 1, None, "false"),
            "last_revision": (None, dataclasses.astuple(usable_record.outcome), usable_record),
        }
        outcome_bad = {
            "outcome_id": (0, -3, True, "7001", 7001.0, None),
            "kind": ("Revision", "", None, "canonical-revision", "failed"),
            "processor_version": ("", None, 1, V.encode()),
            "policy_identity": ("", None, 1, b"none"),
            "first_date": (datetime(2026, 1, 15), "2026-01-15", D.toordinal()),
            "last_date": (datetime(2026, 1, 15), "2026-01-15", D.toordinal()),
            "body_bytes": (usable_record.outcome.body_bytes.decode(), bytearray(usable_record.outcome.body_bytes)),
        }
        quarantine_bad = {
            "outcome_id": (0, True, "8002", None),
            "kind": ("Quarantine", "quarantined", None),
            "processor_version": ("", None),
            "policy_identity": ("", None, 0),
        }
        policy_bad = {
            "policy_id": (0, -1, True, "10", 10.0, None),
            "origins": (None, [A], "org.synthetic.watch", ((HC,),), ((HC, ORIGIN_A, "x"),), (("", ORIGIN_A),),
                        ((HC, ""),), ((HC, None),), ((HC.encode(), ORIGIN_A),), ([HC, ORIGIN_A],)),
            "first_date": (datetime(2026, 1, 13), "2026-01-13", 0),
            "last_date": (datetime(2026, 1, 17), "2026-01-17", 0),
        }
        rest = evidence[1:]
        for name, values in record_bad.items():
            for value in values:
                with self.subTest(record=name, value=repr(value)[:60]):
                    self.refused(INVALID, [dataclasses.replace(usable_record, **{name: value})] + rest, policies)
                    self.refused(INVALID, rest + [dataclasses.replace(quarantined, **{"record_id": 20, name: value})],
                                 policies)
        for name, values in outcome_bad.items():
            for value in values:
                with self.subTest(outcome=name, value=repr(value)[:60]):
                    changed = dataclasses.replace(usable_record.outcome, **{name: value})
                    self.refused(INVALID, [dataclasses.replace(usable_record, outcome=changed)] + rest, policies)
                    self.refused(INVALID, [dataclasses.replace(usable_record, last_revision=changed)] + rest, policies)
                    self.refused(INVALID, [evidence[0], dataclasses.replace(quarantined, last_revision=changed)]
                                 + evidence[2:], policies)
        for name, values in quarantine_bad.items():
            for value in values:
                with self.subTest(quarantine=name, value=repr(value)[:60]):
                    changed = dataclasses.replace(quarantined.outcome, **{name: value})
                    self.refused(INVALID, [evidence[0], dataclasses.replace(quarantined, outcome=changed)]
                                 + evidence[2:], policies)
        for name, values in policy_bad.items():
            for value in values:
                with self.subTest(policy=name, value=repr(value)[:60]):
                    self.refused(INVALID, evidence, [dataclasses.replace(policies[0], **{name: value})])
        for value in (datetime(2026, 1, 15), datetime(2026, 1, 15, tzinfo=UTC), "2026-01-15", None, D.toordinal()):
            with self.subTest(local_date=repr(value)):
                self.refused(INVALID, evidence, policies, local_date=value)
                self.refused(INVALID, local_date=value)
        # Arguments that are not iterables of their values, and elements of the wrong value.
        for value in (None, 5, usable_record):
            with self.subTest(evidence=repr(value)[:40]):
                self.refused(INVALID, value, policies)
        for value in (None, 5, policies[0]):
            with self.subTest(policies=repr(value)[:40]):
                self.refused(INVALID, evidence, value)
        for value in (None, 5, POSITIONS[0]):
            with self.subTest(positions=repr(value)[:40]):
                self.refused(INVALID, evidence, policies, positions=value)
        for element in (policies[0], usable_record.outcome, dataclasses.astuple(usable_record), None,
                        types.SimpleNamespace(**{f.name: getattr(usable_record, f.name)
                                                 for f in dataclasses.fields(usable_record)})):
            with self.subTest(evidence_element=type(element).__name__):
                self.refused(INVALID, evidence + [element], policies)
                self.refused(INVALID, [element], policies)
        for element in (usable_record, dataclasses.astuple(policies[0]), None):
            with self.subTest(policy_element=type(element).__name__):
                self.refused(INVALID, evidence, policies + [element])
        for element in (dataclasses.astuple(POSITIONS[0]), None, usable_record):
            with self.subTest(position_element=type(element).__name__):
                self.refused(INVALID, evidence, policies, positions=[POSITIONS[0], element])
        # A processor version that is not text is refused under one of the two names; which is not pinned.
        for value in (None, 1, V.encode()):
            with self.subTest(processor_version=repr(value)):
                with self.assertRaises(HeartRateSummaryFailure) as caught:
                    derive(processor_version=value)
                self.assertIn(caught.exception.args, ((INVALID,), (UNSUPPORTED,)))
        # The edges of each domain are accepted.
        large = 2**70
        edge = [usable(large, rev(large % 10**6, [(at(D, 8), BPM_MIN), (at(D, 9), BPM_MAX)], outcome_id=large + 1),
                       origin="org.synthetic.é", kind="synthetic-kind-é", selection_id=large + 2)]
        self.derived(edge, [policy(large + 3, [("synthetic-kind-é", "org.synthetic.é")])])

    def test_outcome_shape_must_match_its_kind(self) -> None:
        good = rev(1, [(at(D, 8), 72)])
        lasting = spanning(2, D - DAY, D)
        self.derived([usable(1, good), other(2, "quarantine", lasting)])
        for name in ("first_date", "last_date", "body_bytes"):
            with self.subTest(revision_without=name):
                missing = dataclasses.replace(good, **{name: None})
                self.refused(INVALID, [usable(1, missing)])
                self.refused(INVALID, [usable(1, good), other(2, "quarantine", missing)])
        for kind in ("quarantine", "policy-pending", "unmodeled"):
            base = Outcome(8002, kind, V, "none", None, None, None)
            self.derived([RecordEvidence(2, 502, HC, ORIGIN_A, "projection", base, False, lasting)])
            for name, value in (("first_date", D), ("last_date", D), ("body_bytes", b'{"samples":[]}')):
                with self.subTest(kind=kind, field=name):
                    changed = dataclasses.replace(base, **{name: value})
                    self.refused(INVALID, [RecordEvidence(2, 502, HC, ORIGIN_A, "projection", changed, False,
                                                          lasting)])
                    self.refused(INVALID, [RecordEvidence(2, 502, HC, ORIGIN_A, "projection", changed, True, lasting)])
            with self.subTest(kind=kind, field="all three"):
                changed = dataclasses.replace(base, first_date=D, last_date=D, body_bytes=good.body_bytes)
                self.refused(INVALID, [RecordEvidence(2, 502, HC, ORIGIN_A, "projection", changed, False, lasting)])
            with self.subTest(last_revision_kind=kind):
                for last in (base, dataclasses.replace(base, first_date=D, last_date=D, body_bytes=good.body_bytes)):
                    self.refused(INVALID, [RecordEvidence(2, 502, HC, ORIGIN_A, "projection", base, False, last)])
                    self.refused(INVALID, [usable(1, good), RecordEvidence(3, 503, HC, ORIGIN_A, "conflict", None,
                                                                           False, last)])
        # A first date after the last date, in an outcome or a last revision.
        reversed_dates = dataclasses.replace(lasting, first_date=D, last_date=D - DAY)
        self.refused(INVALID, [usable(1, dataclasses.replace(good, first_date=D + DAY))])
        self.refused(INVALID, [other(2, "quarantine", reversed_dates)])
        self.refused(INVALID, [other(2, "failed", reversed_dates)])
        self.refused(INVALID, [RecordEvidence(1, 501, HC, ORIGIN_A, "projection", good, False, reversed_dates)])
        # One date is a valid span.
        self.assertEqual(good.first_date, good.last_date)

    def test_conflict_selection_has_no_outcome(self) -> None:
        placement = spanning(1, D)
        for outcome in (placement, Outcome(8001, "quarantine", V, "none", None, None, None),
                        Outcome(8001, "policy-pending", V, "none", None, None, None),
                        Outcome(8001, "unmodeled", V, "none", None, None, None)):
            with self.subTest(outcome=outcome.kind):
                self.refused(INVALID, [RecordEvidence(1, 501, HC, ORIGIN_A, "conflict", outcome, False, placement)])
                self.refused(INVALID, [RecordEvidence(1, 501, HC, ORIGIN_A, "conflict", outcome, True, placement)])
        self.refused(INVALID, [RecordEvidence(1, 501, HC, ORIGIN_A, "conflict", None, True, placement)])
        result = self.derived([RecordEvidence(1, 501, HC, ORIGIN_A, "conflict", None, False, placement)])
        self.assertEqual(manifest_of(result)[1], {"record_id": "1", "selection_id": "501", "outcome_id": None,
                                                  "standing": "in-conflict", "processor_version": None,
                                                  "policy_identity": None})

    def test_unsettled_record_is_evidence_pending(self) -> None:
        self.assertEqual(next(item["outcome"] for item in CONTRACT["named_failures"] if item["name"] == PENDING),
                         "retryable")
        evidence, policies = valid_window()
        cases = {
            "on the date": [placed(9, D, fact="pending")],
            "only on D+2": [placed(9, D + 2 * DAY, D + 5 * DAY, fact="pending")],
            "only on D-2": [placed(9, D - 4 * DAY, D - 2 * DAY, fact="pending")],
            "excluded origin": [placed(9, D, fact="pending", origin=ORIGIN_B)],
            "first of many": [placed(9, D, fact="pending")] + evidence,
            "last of many": evidence + [placed(9, D + DAY, fact="pending")],
        }
        for name, items in cases.items():
            with self.subTest(name):
                self.refused(PENDING, items, policies)
                self.refused(PENDING, items)
        # On a date that is selection-unresolved, or under a combining policy.
        two = [series(1, [(at(D, 8), 72)]), series(2, [(at(D, 9), 80)], origin=ORIGIN_B), placed(9, D, fact="pending")]
        self.refused(PENDING, two)
        self.refused(PENDING, two, [policy(10, [ORIGIN_A, ORIGIN_B])])
        # The pending record's last revision is not read.
        garbage = dataclasses.replace(spanning(9, D), body_bytes=b"\xff not a body")
        self.refused(PENDING, evidence + [other(9, "pending", garbage)], policies)
        # A failed job with no outcome is settled: it is failed, not pending.
        result = self.derived(evidence + [placed(9, D, fact="failed")], policies)
        self.assertEqual(standings(result)[9], "failed")

    def test_mixed_processor_versions_are_refused(self) -> None:
        evidence, policies = valid_window()
        other_version = "interpret-heart-rate@2"
        for number in range(4):
            record = evidence[number]
            with self.subTest(record=number):
                if record.outcome is not None:
                    changed = dataclasses.replace(record, outcome=dataclasses.replace(
                        record.outcome, processor_version=other_version))
                    self.refused(INVALID, evidence[:number] + [changed] + evidence[number + 1:], policies)
                changed = dataclasses.replace(record, last_revision=dataclasses.replace(
                    record.last_revision, processor_version=other_version))
                self.refused(INVALID, evidence[:number] + [changed] + evidence[number + 1:], policies)
        # Even a record that is excluded on the date, or outside the date, carries its version.
        excluded = placed(9, D, fact="quarantine", origin=ORIGIN_B)
        excluded = dataclasses.replace(excluded, outcome=dataclasses.replace(excluded.outcome,
                                                                             processor_version="interpret-steps@1"))
        self.refused(INVALID, evidence + [excluded], policies)
        # Every version matching an unsupported argument is the processor refusal, not a mix (R4).
        self.refused(UNSUPPORTED, [dataclasses.replace(
            evidence[1], outcome=dataclasses.replace(evidence[1].outcome, processor_version=other_version),
            last_revision=dataclasses.replace(evidence[1].last_revision, processor_version=other_version))],
            processor_version=other_version)

    def test_unsupported_processor_is_refused(self) -> None:
        self.assertEqual(next(item["outcome"] for item in CONTRACT["named_failures"] if item["name"] == UNSUPPORTED),
                         "refusal")
        placement = spanning(1, D)
        for version in ("interpret-heart-rate@2", "interpret-steps@1", "INTERPRET-HEART-RATE@1",
                        "interpret-heart-rate@1 ", "interpret-heart-rate@01"):
            with self.subTest(version=version):
                self.refused(UNSUPPORTED, processor_version=version)
                moved = dataclasses.replace(placement, processor_version=version)
                self.refused(UNSUPPORTED, [RecordEvidence(1, 501, HC, ORIGIN_A, "projection", None, True, moved)],
                             processor_version=version)
                self.refused(UNSUPPORTED, [usable(1, moved)], [policy(10, [ORIGIN_A])], processor_version=version)
        self.derived([usable(1, placement)])

    def test_repeated_record_is_refused(self) -> None:
        evidence, policies = valid_window()
        first = evidence[0]
        for repeat in (first, dataclasses.replace(first), dataclasses.replace(first, selection_id=900),
                       dataclasses.replace(first, origin=ORIGIN_B), dataclasses.replace(evidence[1], record_id=1),
                       dataclasses.replace(evidence[3], record_id=1)):
            with self.subTest(repeat=repr(repeat)[:80]):
                self.refused(INVALID, evidence + [repeat], policies)
                self.refused(INVALID, [repeat] + evidence, policies)
        many = [placed(100 + k, D, fact="quarantine") for k in range(200)]
        self.refused(INVALID, many + [placed(150, D + DAY, fact="failed")])
        self.derived(many + evidence, policies)

    def test_records_and_policies_outside_the_window_are_refused(self) -> None:
        anchor = series(1, [(at(D, 8), 72)])
        for first, last in ((D + 3 * DAY, D + 5 * DAY), (D - 6 * DAY, D - 3 * DAY), (D + 3 * DAY, D + 3 * DAY),
                            (D - 3 * DAY, D - 3 * DAY)):
            with self.subTest(span=(first.isoformat(), last.isoformat())):
                outside = spanning(5, first, last)
                self.refused(INVALID, [anchor, usable(5, outside)])
                for fact in ("quarantine", "failed", "conflict", "unmodeled"):
                    self.refused(INVALID, [anchor, other(5, fact, outside)])
        for first, last in ((D + 2 * DAY, D + 9 * DAY), (D - 9 * DAY, D - 2 * DAY), (D - 10 * DAY, D + 10 * DAY)):
            with self.subTest(meets=(first.isoformat(), last.isoformat())):
                self.derived([anchor, usable(5, spanning(5, first, last))])
                self.derived([anchor, other(5, "quarantine", spanning(5, first, last))])
        for first, last in ((D + 3 * DAY, D + 9 * DAY), (None, D - 3 * DAY), (D + 3 * DAY, None),
                            (D - 30 * DAY, D - 3 * DAY)):
            with self.subTest(policy=(first, last)):
                self.refused(INVALID, [anchor], [policy(10, [ORIGIN_A], first, last)])
        for first, last in ((None, None), (D + 2 * DAY, D + 2 * DAY), (D - 2 * DAY, D - 2 * DAY), (None, D - 2 * DAY),
                            (D + 2 * DAY, None)):
            with self.subTest(policy_meets=(first, last)):
                self.derived([anchor], [policy(10, [ORIGIN_A], first, last)])
        # At the ends of the calendar the window is clipped.
        start = date(1, 1, 1)
        early = series(1, [(at(date(1, 1, 3), 8), 72)])
        self.derived([early], [policy(10, [ORIGIN_A], None, date(1, 1, 3))], local_date=start)
        self.refused(INVALID, [early], [policy(10, [ORIGIN_A], date(1, 1, 4), None)], local_date=start)
        self.refused(INVALID, [series(1, [(at(date(1, 1, 4), 8), 72)])], local_date=start)
        end = date(9999, 12, 31)
        late = series(1, [(at(date(9999, 12, 29), 8), 72), (at(end, 23, 59, 59), 80)])
        result = self.derived([late], local_date=end)
        self.assertEqual(value_of(result), (1, 80, 80, 80))
        self.refused(INVALID, [series(1, [(at(date(9999, 12, 28), 8), 72)])], local_date=end)

    def test_overlapping_or_malformed_policies_are_refused(self) -> None:
        evidence, _ = valid_window()
        overlapping = (
            [policy(10, [ORIGIN_A], D - 2 * DAY, D), policy(11, [ORIGIN_B], D, D + 2 * DAY)],
            [policy(10, [ORIGIN_A]), policy(11, [ORIGIN_B], D, D)],
            [policy(10, [ORIGIN_A], None, D), policy(11, [ORIGIN_A], D - DAY, None)],
            [policy(10, [ORIGIN_A], D + 2 * DAY, None), policy(11, [ORIGIN_B], None, D + 2 * DAY)],
            [policy(10, [ORIGIN_A], D, D), policy(10, [ORIGIN_A], D, D)],
        )
        for number, policies in enumerate(overlapping):
            with self.subTest(overlap=number):
                self.refused(INVALID, evidence, policies)
                self.refused(INVALID, evidence, list(reversed(policies)))
        malformed = (
            policy(10, []),
            policy(10, [ORIGIN_A, ORIGIN_A]),
            policy(10, [ORIGIN_A, ORIGIN_B, ORIGIN_A]),
            policy(10, [ORIGIN_A], D + DAY, D),
        )
        for number, item in enumerate(malformed):
            with self.subTest(malformed=number):
                self.refused(INVALID, evidence, [item])
                self.refused(INVALID, [], [item])
        # Adjacent policies, and policies that share an origin but no date, are accepted.
        self.derived(evidence, [policy(10, [ORIGIN_A], None, D - DAY), policy(11, [ORIGIN_A], D, D),
                                policy(12, [ORIGIN_B, ORIGIN_A], D + DAY, None)])
        self.derived(evidence, [policy(10, [(KIND_B, ORIGIN_A), A], D, D)])

    def test_refused_positions_are_input_invalid(self) -> None:
        evidence, policies = valid_window()
        receipt = datetime(2026, 1, 16, 6, tzinfo=UTC)
        refused = {
            "empty tuple": (),
            "empty list": [],
            "empty iterator": iter(()),
            "naive receipt": [DeliveryPosition("installation-a", 1, datetime(2026, 1, 16, 6), receipt)],
            "processed before receipt": [DeliveryPosition("installation-a", 1, receipt, receipt - timedelta(microseconds=1))],
            "repeated installation": [DeliveryPosition("installation-a", 1, receipt, receipt),
                                      DeliveryPosition("installation-a", 2, receipt, receipt)],
            "sequence 0": [DeliveryPosition("installation-a", 0, receipt, receipt)],
            "bool sequence": [DeliveryPosition("installation-a", True, receipt, receipt)],
            "empty installation": [DeliveryPosition("", 1, receipt, receipt)],
            "not a position": [dataclasses.astuple(POSITIONS[0])],
        }
        for name, positions in refused.items():
            for given_evidence, given_policies in ((evidence, policies), ([], [])):
                with self.subTest(name, evidence=len(given_evidence)):
                    if isinstance(positions, collections.abc.Iterator):
                        positions = iter(())
                    self.refused(INVALID, given_evidence, given_policies, positions=positions)
        # A refusal of positions is the caller's fault, not a defect, whatever else the date holds.
        rich, rich_policies = rich_window()
        self.refused(INVALID, rich, rich_policies, positions=())
        # Positions summary-contract@1 accepts are passed to it unchanged and appear in the watermark.
        self.derived(evidence, policies, positions=[DeliveryPosition("installation-a", 2**70, receipt, receipt)])
        self.derived(evidence, policies, positions=POSITIONS, given_positions=iter(POSITIONS))

    def test_evidence_window_is_exact(self) -> None:
        self.assertEqual([(p.name, p.kind, p.default) for p in inspect.signature(evidence_window).parameters.values()],
                         [("local_date", inspect.Parameter.KEYWORD_ONLY, inspect.Parameter.empty),
                          ("evidence", inspect.Parameter.KEYWORD_ONLY, inspect.Parameter.empty)])
        evidence, _ = valid_window()
        for day in (D, date(2024, 2, 28), date(2024, 3, 1), date(2025, 12, 31), date(1, 1, 1), date(1, 1, 2),
                    date(1, 1, 3), date(1, 1, 4), date(9999, 12, 31), date(9999, 12, 30), date(9999, 12, 29)):
            low = date.fromordinal(max(day.toordinal() - WINDOW_DAYS, 1))
            high = date.fromordinal(min(day.toordinal() + WINDOW_DAYS, date.max.toordinal()))
            for given in ((), [], evidence, iter(evidence), tuple(evidence)):
                with self.subTest(day=day.isoformat(), evidence=type(given).__name__):
                    window = evidence_window(local_date=day, evidence=given)
                    self.assertEqual(window, (low, high))
                    self.assertIs(type(window), tuple)
                    self.assertEqual([type(item) for item in window], [date, date])
        self.assertEqual(evidence_window(local_date=D, evidence=()), (date(2026, 1, 13), date(2026, 1, 17)))
        self.assertEqual(evidence_window(local_date=date(2024, 3, 1), evidence=()), (date(2024, 2, 28),
                                                                                    date(2024, 3, 3)))
        # Its arguments are checked as R4 checks them.
        for value in (datetime(2026, 1, 15), "2026-01-15", None, D.toordinal()):
            with self.subTest(local_date=repr(value)):
                self.window_refused(local_date=value, evidence=())
        for value in (None, 5, evidence[0]):
            with self.subTest(evidence=repr(value)[:40]):
                self.window_refused(local_date=D, evidence=value)
        for element in (None, policy(10, [ORIGIN_A]), evidence[0].outcome, dataclasses.astuple(evidence[0]),
                        dataclasses.replace(evidence[0], record_id=0), dataclasses.replace(evidence[0], origin=""),
                        dataclasses.replace(evidence[0], job_failed=None)):
            with self.subTest(element=repr(element)[:60]):
                self.window_refused(local_date=D, evidence=evidence + [element])


# ---- R5 ----

class R5ReadingTheBody(Checks):
    def test_body_is_read_exactly(self) -> None:
        for name, vector in sorted(HEART_RATE_VECTORS.items()):
            with self.subTest(vector=name):
                data = vector["bytes"].encode("utf-8")
                record = vector["projection"]["record"]
                fallback = () if "start_zone_offset" in record else (UTC_FALLBACK,)
                lmt = datetime.fromisoformat(vector["projection"]["metadata"]["last_modified_time"])
                outcome = outcome_of(interpreted(data, 31, fallback, lmt), 7031)
                origin = vector["projection"]["metadata"]["data_origin"]["package_name"]
                result = self.derived([usable(31, outcome, origin=origin)], local_date=outcome.first_date)
                bpms = [sample["beats_per_minute"] for sample in record["samples"]]
                self.assertEqual(value_of(result), (len(bpms), sum(bpms), min(bpms), max(bpms)))
                self.assertEqual(groups_of(result), (0, 0))
                if fallback:
                    self.assertIn("inferred-attribution", result.header.evidence_conditions)
                    self.assertEqual(result.header.fallback_timezone_identities, (outcome.policy_identity,))
        # Bodies of records without a usable revision are not read.
        garbage = dataclasses.replace(spanning(2, D), body_bytes=b"\xff not a body")
        anchor = series(1, [(at(D, 8), 72), (at(D, 9), 80)])
        for fact in ("quarantine", "failed", "failed-after-revision", "policy-pending", "unmodeled", "conflict"):
            with self.subTest(unread=fact):
                result = self.derived([anchor, other(2, fact, garbage)])
                self.assertEqual(value_of(result), (2, 152, 72, 80))

    def test_instant_text_becomes_exact_nanoseconds(self) -> None:
        texts = ("2026-01-15T12:00:00Z", "2026-01-15T12:00:00.000Z", "2026-01-15T12:00:00.000000Z",
                 "2026-01-15T12:00:00.000000000Z")
        records = [series(k + 1, [(text, 72), (at(D, 13, 0, 0, k), 80 + k)]) for k, text in enumerate(texts)]
        with spying("resolve") as calls:
            result = self.derived(records)
        self.assertEqual(value_of(result), (5, 72 + 80 + 81 + 82 + 83, 72, 83))
        self.assertEqual(groups_of(result), (1, 4))
        self.assertIn("duplicate-grouped", result.header.evidence_conditions)
        self.assertEqual(len(calls), 1)
        instants = sorted(item.instant_ns for item in calls[0][0])
        self.assertEqual(instants, [at(D, 12)] * 4 + [at(D, 13, 0, 0, k) for k in range(4)])
        self.assertTrue(all(type(item.instant_ns) is int for item in calls[0][0]))
        # The same instants with different values are a tie.
        tied = [series(k + 1, [(text, 72 + k)]) for k, text in enumerate(texts)]
        result = self.derived(tied)
        self.assertEqual(set(standings(result).values()), {"unresolved"})
        self.assertEqual(result.header.evidence_conditions, ("equal-time-conflict",))
        # Every spelling of one instant is that instant: a millisecond fraction is padded to nanoseconds.
        spellings = [series(1, [("2026-01-15T12:00:00.500Z", 72), ("2026-01-15T12:00:01.250Z", 80)]),
                     series(2, [("2026-01-15T12:00:00.500000Z", 72), ("2026-01-15T12:00:01.000000250Z", 81)]),
                     series(3, [("2026-01-15T12:00:00.500000000Z", 72), ("2026-01-15T12:00:01.250000Z", 80)])]
        with spying("resolve") as calls:
            result = self.derived(spellings)
        self.assertEqual(value_of(result), (3, 72 + 80 + 81, 72, 81))
        self.assertEqual(groups_of(result), (2, 5))
        self.assertEqual(sorted(item.instant_ns for item in calls[0][0]),
                         [at(D, 12, 0, 0, 500_000_000)] * 3 + [at(D, 12, 0, 1, 250)]
                         + [at(D, 12, 0, 1, 250_000_000)] * 2)
        # Adjacent nanoseconds, and fractions that differ only past the millisecond, are distinct instants.
        apart = [series(1, [("2026-01-15T12:00:00Z", 72), ("2026-01-15T12:00:00.500Z", 74)]),
                 series(2, [("2026-01-15T12:00:00.000000001Z", 73), ("2026-01-15T12:00:00.499999999Z", 75)])]
        result = self.derived(apart)
        self.assertEqual(value_of(result), (4, 72 + 73 + 74 + 75, 72, 75))
        self.assertEqual(set(standings(result).values()), {"contributing"})

    def test_malformed_bodies_are_refused(self) -> None:
        good = rev(1, [(at(D, 8), 72)])
        self.assertEqual(good.body_bytes, b'{"samples":[{"beats_per_minute":72,"local_date":"2026-01-15",'
                                          b'"time":"2026-01-15T08:00:00Z"}]}')
        neighbour = series(2, [(at(D, 9), 80)])

        def sample(**changes) -> dict:
            item = {"beats_per_minute": 72, "local_date": "2026-01-15", "time": "2026-01-15T08:00:00Z"}
            item.update(changes)
            return {key: value for key, value in item.items() if value is not ...}

        bodies = {
            "empty": b"",
            "not JSON": b"not json",
            "not UTF-8": b'{"samples":[{"beats_per_minute":72,"time":"2026-01-15T08:00:00Z\xff"}]}',
            "byte order mark": b"\xef\xbb\xbf" + good.body_bytes,
            "trailing newline": good.body_bytes + b"\n",
            "whitespace": b'{"samples": [{"beats_per_minute":72,"local_date":"2026-01-15","time":"2026-01-15T08:00:00Z"}]}',
            "keys out of order": b'{"samples":[{"time":"2026-01-15T08:00:00Z","beats_per_minute":72}]}',
            "escaped text": good.body_bytes.replace(b'"time":"2', b'"time":"\\u0032'),
            "repeated key": b'{"samples":[],"samples":[]}',
            "a list": b"[]",
            "no samples key": b"{}",
            "samples not a list": b'{"samples":{}}',
            "extra key": b'{"extra":1,"samples":[]}',
            "sample not an object": b'{"samples":[72]}',
            "no time": body_with(sample(time=...)),
            "no beats per minute": body_with(sample(beats_per_minute=...)),
            "extra sample key": body_with(sample(value=72)),
            "bpm 0": body_with(sample(beats_per_minute=0)),
            "bpm 301": body_with(sample(beats_per_minute=301)),
            "bpm -1": body_with(sample(beats_per_minute=-1)),
            "bpm fraction": b'{"samples":[{"beats_per_minute":72.5,"time":"2026-01-15T08:00:00Z"}]}',
            "bpm with a zero fraction": b'{"samples":[{"beats_per_minute":72.0,"time":"2026-01-15T08:00:00Z"}]}',
            "bpm exponent": b'{"samples":[{"beats_per_minute":7.2e1,"time":"2026-01-15T08:00:00Z"}]}',
            "bpm true": body_with(sample(beats_per_minute=True)),
            "bpm text": body_with(sample(beats_per_minute="72")),
            "bpm null": body_with(sample(beats_per_minute=None)),
            "time without Z": body_with(sample(time="2026-01-15T08:00:00")),
            "time with an offset": body_with(sample(time="2026-01-15T08:00:00+00:00")),
            "time with four fraction digits": body_with(sample(time="2026-01-15T08:00:00.1234Z")),
            "time with one fraction digit": body_with(sample(time="2026-01-15T08:00:00.5Z")),
            "time with a space": body_with(sample(time="2026-01-15 08:00:00Z")),
            "time lower-case": body_with(sample(time="2026-01-15t08:00:00z")),
            "month 13": body_with(sample(time="2026-13-01T08:00:00Z")),
            "February 30": body_with(sample(time="2026-02-30T08:00:00Z")),
            "hour 24": body_with(sample(time="2026-01-15T24:00:00Z")),
            "minute 60": body_with(sample(time="2026-01-15T08:60:00Z")),
            "leap second": body_with(sample(time="2026-01-15T23:59:60Z")),
            "time as a number": body_with(sample(time=1768464000)),
            "local date short": body_with(sample(local_date="2026-1-15")),
            "local date with a time": body_with(sample(local_date="2026-01-15T00:00:00Z")),
            "local date invalid": body_with(sample(local_date="2026-02-30")),
            "local date as a number": body_with(sample(local_date=20260115)),
            "local date null": body_with(sample(local_date=None)),
        }
        for name, body in bodies.items():
            with self.subTest(name):
                bad = dataclasses.replace(good, body_bytes=body)
                self.refused(INVALID, [usable(1, bad)])
                self.refused(INVALID, [neighbour, usable(1, bad)])
                # Every usable revision record's body is read, even one excluded on every date.
                self.refused(INVALID, [neighbour, usable(1, bad, origin=ORIGIN_B)], [policy(10, [ORIGIN_A])])
        accepted = (
            body_with(),
            body_with(sample(beats_per_minute=BPM_MIN), sample(beats_per_minute=BPM_MAX, time="2026-01-15T08:00:01Z")),
            body_with(sample(local_date=..., time="2026-01-15T08:00:00.123Z")),
            body_with(sample(time="2026-01-15T08:00:00.123456Z"), sample(time="2026-01-15T08:00:00.123456789Z")),
        )
        for number, body in enumerate(accepted):
            with self.subTest(accepted=number):
                self.derived([neighbour, usable(1, dataclasses.replace(good, body_bytes=body))])

    def test_sample_date_outside_its_span_is_refused(self) -> None:
        good = rev(1, [(at(D, 8), 72)])
        for when in (D + DAY, D - DAY, D + 30 * DAY, date(1, 1, 1)):
            with self.subTest(local_date=when.isoformat()):
                body = body_with({"beats_per_minute": 72, "local_date": when.isoformat(),
                                  "time": "2026-01-15T08:00:00Z"})
                self.refused(INVALID, [usable(1, dataclasses.replace(good, body_bytes=body))])
        # The ends of the span are inside it, and a sample may be dated outside the window if inside its span.
        wide = rev(2, [(at(D - DAY, 8), 70), (at(D + DAY, 8), 74)], start=at(D - 4 * DAY), end=at(D + DAY, 9))
        self.assertEqual((wide.first_date, wide.last_date), (D - 4 * DAY, D + DAY))
        body = body_with({"beats_per_minute": 61, "local_date": (D - 4 * DAY).isoformat(),
                          "time": text_of(at(D - 4 * DAY, 1))},
                         {"beats_per_minute": 70, "local_date": (D - DAY).isoformat(), "time": text_of(at(D - DAY, 8))},
                         {"beats_per_minute": 74, "local_date": (D + DAY).isoformat(), "time": text_of(at(D + DAY, 8))})
        result = self.derived([usable(2, dataclasses.replace(wide, body_bytes=body))])
        self.assertEqual(standings(result), {})
        result = self.derived([usable(2, dataclasses.replace(wide, body_bytes=body))], local_date=D + DAY)
        self.assertEqual(value_of(result), (1, 74, 74, 74))


# ---- R6 ----

class R6SourceSelection(Checks):
    def two_origins(self):
        first = series(1, [(at(D, 8), 72), (at(D, 9), 80)])
        second = series(2, [(at(D, 8, 30), 100), (at(D, 10), 110)], origin=ORIGIN_B)
        return first, second

    def test_policy_admits_only_its_origins(self) -> None:
        first, second = self.two_origins()
        for policies, kept, value in (
            ([policy(10, [ORIGIN_A], D, D)], {1: "contributing"}, (2, 152, 72, 80)),
            ([policy(10, [ORIGIN_B], D, D)], {2: "contributing"}, (2, 210, 100, 110)),
            ([policy(10, [ORIGIN_B], None, None)], {2: "contributing"}, (2, 210, 100, 110)),
            ([policy(10, [(KIND_B, ORIGIN_A)], D - 2 * DAY, D)], {}, None),
            ([policy(10, [ORIGIN_C], D, None)], {}, None),
        ):
            with self.subTest(policies=policies[0].origins):
                result = self.derived([first, second], policies)
                self.assertEqual(standings(result), kept)
                self.assertEqual(value_of(result), value)
                self.assertEqual(result.header.source_selection_policy, 10)
                self.assertEqual(result.header.primary_state, "measured" if kept else "missing")
        # An origin is the pair of source-system kind and origin.
        other_kind = series(3, [(at(D, 11), 90)], kind=KIND_B)
        result = self.derived([first, other_kind], [policy(10, [A])])
        self.assertEqual(standings(result), {1: "contributing"})
        result = self.derived([first, other_kind], [policy(10, [(KIND_B, ORIGIN_A)])])
        self.assertEqual(standings(result), {3: "contributing"})

    def test_excluded_records_have_no_entry(self) -> None:
        first = series(1, [(at(D, 8), 72), (at(D, 9), 80)])
        excluded = [
            series(2, [(at(D, 8), 99), (at(D, 9), 80)], origin=ORIGIN_B),
            placed(3, D, fact="failed", origin=ORIGIN_B),
            placed(4, D, fact="failed-after-revision", origin=ORIGIN_B),
            placed(5, D, fact="quarantine", origin=ORIGIN_B),
            placed(6, D, fact="conflict", origin=ORIGIN_B),
            placed(7, D, fact="unmodeled", origin=ORIGIN_B),
            placed(8, D, fact="policy-pending", origin=ORIGIN_B),
            series(9, [(at(D, 8), 72)], origin=ORIGIN_A, kind=KIND_B),
        ]
        for policies in ([policy(10, [ORIGIN_A])], [policy(10, [ORIGIN_A], D, D)]):
            alone = self.derived([first], policies)
            self.assertEqual(standings(alone), {1: "contributing"})
            for record in excluded:
                with self.subTest(record=record.record_id):
                    # The excluded record changes nothing: its samples do not tie, group, or count on D.
                    self.assertEqual(self.derived([first, record], policies), alone)
            self.assertEqual(self.derived([first] + excluded, policies), alone)
        # Under a combining policy, records of origins it does not list are excluded too.
        combining = [policy(10, [ORIGIN_A, ORIGIN_C])]
        result = self.derived([first] + excluded, combining)
        self.assertEqual(standings(result), {1: "unresolved"})

    def test_single_origin_contributes_without_a_policy(self) -> None:
        records = [series(1, [(at(D, 8), 72)]), series(2, [(at(D, 9), 80)]), series(3, [(at(D, 10), 90)],
                                                                                    start=at(D - DAY, 22))]
        result = self.derived(records)
        self.assertEqual(standings(result), {1: "contributing", 2: "contributing", 3: "contributing"})
        self.assertEqual(value_of(result), (3, 242, 72, 90))
        self.assertIsNone(result.header.source_selection_policy)
        self.assertEqual((result.header.primary_state, result.header.evidence_conditions), ("measured", ()))
        self.assertIn(b'"source_selection_policy":null', result.header_bytes)
        # A policy on another date does not apply to D.
        result = self.derived(records, [policy(10, [ORIGIN_B], D + DAY, None)])
        self.assertEqual(standings(result), {1: "contributing", 2: "contributing", 3: "contributing"})
        self.assertIsNone(result.header.source_selection_policy)

    def test_two_origins_without_a_policy_are_selection_unresolved(self) -> None:
        first, second = self.two_origins()
        result = self.derived([first, second])
        self.assertEqual(standings(result), {1: "unresolved", 2: "unresolved"})
        self.assertEqual((result.header.primary_state, result.header.evidence_conditions, result.body_bytes),
                         ("unresolved", ("selection-unresolved",), None))
        self.assertIsNone(result.header.source_selection_policy)
        # A usable record placed on D with no sample there is an available origin, and is unresolved too.
        touching = series(2, [(at(D + DAY, 9), 80)], start=at(D, 20), origin=ORIGIN_B)
        self.assertEqual((touching.last_revision.first_date, touching.last_revision.last_date), (D, D + DAY))
        result = self.derived([first, touching])
        self.assertEqual(standings(result), {1: "unresolved", 2: "unresolved"})
        empty = series(2, [], start=at(D, 1), end=at(D, 2), origin=ORIGIN_B)
        self.assertEqual(standings(self.derived([first, empty])), {1: "unresolved", 2: "unresolved"})
        # Records without a usable revision keep their own standing.
        result = self.derived([first, second, placed(3, D, fact="failed", origin=ORIGIN_C),
                               placed(4, D, fact="quarantine")])
        self.assertEqual(standings(result), {1: "unresolved", 2: "unresolved", 3: "failed", 4: "quarantined"})
        self.assertEqual(result.header.primary_state, "failed")
        # Two kinds with one origin text are two origins.
        result = self.derived([first, series(3, [(at(D, 10), 90)], kind=KIND_B)])
        self.assertEqual(standings(result), {1: "unresolved", 3: "unresolved"})
        # Many records of the two origins are all unresolved.
        many = [series(10 + k, [(at(D, 1, k), 60 + k)], origin=(ORIGIN_A, ORIGIN_B)[k % 2]) for k in range(6)]
        self.assertEqual(set(standings(self.derived(many)).values()), {"unresolved"})

    def test_combining_policy_is_selection_unresolved(self) -> None:
        first, second = self.two_origins()
        third = series(3, [(at(D, 11), 64)], origin=ORIGIN_C)
        combining = policy(10, [ORIGIN_A, ORIGIN_B], D - 2 * DAY, D + 2 * DAY)
        result = self.derived([first, second, third], [combining])
        self.assertEqual(standings(result), {1: "unresolved", 2: "unresolved"})
        self.assertEqual((result.header.primary_state, result.header.evidence_conditions, result.body_bytes),
                         ("unresolved", ("selection-unresolved",), None))
        self.assertEqual(result.header.source_selection_policy, 10)
        # The rule holds when only one of the policy's origins wrote samples (Decision 14).
        result = self.derived([first, third], [combining])
        self.assertEqual(standings(result), {1: "unresolved"})
        self.assertEqual(result.header.evidence_conditions, ("selection-unresolved",))
        # And when it lists three origins, or when its records are many.
        result = self.derived([first, second, third], [policy(10, [ORIGIN_C, ORIGIN_B, ORIGIN_A])])
        self.assertEqual(standings(result), {1: "unresolved", 2: "unresolved", 3: "unresolved"})
        # Listed records without a usable revision keep their standing.
        result = self.derived([first, placed(4, D, fact="failed"), placed(5, D, fact="conflict", origin=ORIGIN_B)],
                              [combining])
        self.assertEqual(standings(result), {1: "unresolved", 4: "failed", 5: "in-conflict"})
        # A combining policy on a neighbouring date leaves D to its own selection.
        result = self.derived([first], [policy(10, [ORIGIN_A, ORIGIN_B], D + DAY, None)])
        self.assertEqual(standings(result), {1: "contributing"})

    def test_origin_count_ignores_records_without_a_usable_revision(self) -> None:
        first = series(1, [(at(D, 8), 72), (at(D, 9), 80)])
        expected = {"quarantine": "quarantined", "failed": "failed", "failed-after-revision": "failed",
                    "failed-after-quarantine": "failed", "policy-pending": "policy-pending",
                    "unmodeled": "unresolved", "conflict": "in-conflict"}
        for fact, standing in expected.items():
            with self.subTest(fact):
                result = self.derived([first, placed(2, D, fact=fact, origin=ORIGIN_B)])
                self.assertEqual(standings(result), {1: "contributing", 2: standing})
                self.assertEqual(value_of(result), (2, 152, 72, 80))
                self.assertNotIn("selection-unresolved", result.header.evidence_conditions)
                self.assertEqual(result.header.primary_state, "partial")
        everything = [first] + [placed(2 + k, D, fact=fact, origin=(ORIGIN_B, ORIGIN_C)[k % 2])
                                for k, fact in enumerate(expected)]
        result = self.derived(everything)
        self.assertEqual(standings(result)[1], "contributing")
        self.assertNotIn("selection-unresolved", result.header.evidence_conditions)
        # Only records with no usable revision of the second origin: none counts, so nothing is unresolved.
        result = self.derived([placed(2, D, fact="quarantine"), placed(3, D, fact="failed", origin=ORIGIN_B)])
        self.assertEqual(standings(result), {2: "quarantined", 3: "failed"})
        # A usable revision of a second origin placed only on another date does not count on D.
        result = self.derived([first, series(4, [(at(D + DAY, 9), 80)], origin=ORIGIN_B)])
        self.assertEqual(standings(result), {1: "contributing"})
        # A usable one placed on D does.
        result = self.derived([first, series(4, [(at(D + DAY, 9), 80)], start=at(D, 23), origin=ORIGIN_B)])
        self.assertEqual(standings(result), {1: "unresolved", 4: "unresolved"})

    def test_neighbouring_dates_use_their_own_selection(self) -> None:
        # D 21:00Z is on D at +00:00 (origin A) and on D+1 at +05:00 (origin B), with the same value.
        evidence, policies = cross_date_window()
        first, second, fourth = evidence
        self.assertEqual([s["local_date"] for s in json.loads(second.outcome.body_bytes)["samples"]],
                         [(D + DAY).isoformat()] * 2)
        # D+1 selects B: the instant is a group across dates, so A is unallocatable on D.
        result = self.derived(evidence, policies)
        self.assertEqual(standings(result), {1: "unresolved", 4: "contributing"})
        # D+1 selects A: B's samples are not admitted anywhere, so A contributes on D.
        result = self.derived(evidence, [policy(10, [ORIGIN_A])])
        self.assertEqual(standings(result), {1: "contributing", 4: "contributing"})
        self.assertEqual(value_of(result), (3, 60 + 72 + 66, 60, 72))
        # D+1 is selection-unresolved: B is not admitted there either.
        third = series(3, [(at(D + DAY, 8), 68)])
        result = self.derived(evidence + [third], [policy(10, [ORIGIN_A], None, D)])
        self.assertEqual(standings(result), {1: "contributing", 4: "contributing"})
        self.assertEqual(standings(self.derived(evidence + [third], [policy(10, [ORIGIN_A], None, D)],
                                                local_date=D + DAY)), {2: "unresolved", 3: "unresolved"})
        # No policy anywhere: each date has one available origin, so both are admitted and the group crosses dates.
        result = self.derived(evidence)
        self.assertEqual(standings(result), {1: "unresolved", 4: "contributing"})
        self.assertIsNone(result.header.source_selection_policy)
        result = self.derived(evidence, local_date=D + DAY)
        self.assertEqual(standings(result), {2: "unresolved"})


# ---- R7 ----

class R7Standings(Checks):
    def test_standing_follows_processing_facts(self) -> None:
        facts = {
            1: ("revision", "contributing", "measured"),
            2: ("failed", "failed", "failed"),
            3: ("quarantine", "quarantined", "quarantined"),
            4: ("policy-pending", "policy-pending", "policy-pending"),
            5: ("unmodeled", "unresolved", "unresolved"),
            6: ("conflict", "in-conflict", "unresolved"),
        }
        records = {}
        for record_id, (fact, _, _) in facts.items():
            records[record_id] = placed(record_id, D, fact=fact, policy_identity="policy-synthetic-q")
        for record_id, (fact, standing, state) in facts.items():
            with self.subTest(fact):
                result = self.derived([records[record_id]])
                self.assertEqual(standings(result), {record_id: standing})
                self.assertEqual(result.header.primary_state, state)
        result = self.derived(list(records.values()), [policy(10, [ORIGIN_A])])
        self.assertEqual(manifest_of(result), {
            1: {"record_id": "1", "selection_id": "501", "outcome_id": "7001", "standing": "contributing",
                "processor_version": V, "policy_identity": "none"},
            2: {"record_id": "2", "selection_id": "502", "outcome_id": None, "standing": "failed",
                "processor_version": V, "policy_identity": None},
            3: {"record_id": "3", "selection_id": "503", "outcome_id": "8003", "standing": "quarantined",
                "processor_version": V, "policy_identity": "policy-synthetic-q"},
            4: {"record_id": "4", "selection_id": "504", "outcome_id": "8004", "standing": "policy-pending",
                "processor_version": V, "policy_identity": "policy-synthetic-q"},
            5: {"record_id": "5", "selection_id": "505", "outcome_id": "8005", "standing": "unresolved",
                "processor_version": V, "policy_identity": "policy-synthetic-q"},
            6: {"record_id": "6", "selection_id": "506", "outcome_id": None, "standing": "in-conflict",
                "processor_version": None, "policy_identity": None},
        })
        self.assertEqual(result.header.primary_state, "partial")
        self.assertEqual(result.header.evidence_conditions, ("source-conflict",))
        # The selection identity is the record's latest selection, whatever it is.
        moved = dataclasses.replace(records[3], selection_id=2**65)
        self.assertEqual(manifest_of(self.derived([moved]))[3]["selection_id"], str(2**65))

    def test_failed_job_overrides_an_earlier_outcome(self) -> None:
        earlier = series(1, [(at(D, 8), 72), (at(D, 9), 80)], fact="failed-after-revision")
        self.assertIsNotNone(earlier.outcome)
        result = self.derived([earlier])
        self.assertEqual(manifest_of(result)[1], {"record_id": "1", "selection_id": "501", "outcome_id": None,
                                                  "standing": "failed", "processor_version": V,
                                                  "policy_identity": None})
        self.assertEqual((result.header.primary_state, result.body_bytes), ("failed", None))
        # Its samples neither count, group, nor tie.
        second = series(2, [(at(D, 8), 99), (at(D, 10), 90)])
        result = self.derived([earlier, second])
        self.assertEqual(standings(result), {1: "failed", 2: "contributing"})
        self.assertEqual(value_of(result), (2, 189, 90, 99))
        self.assertEqual(groups_of(result), (0, 0))
        for fact in ("failed-after-quarantine",):
            self.assertEqual(standings(self.derived([placed(3, D, fact=fact)])), {3: "failed"})
        for kind in ("policy-pending", "unmodeled", "quarantine"):
            with self.subTest(kind):
                record = placed(3, D, fact=kind)
                record = dataclasses.replace(record, job_failed=True)
                result = self.derived([record, second])
                self.assertEqual(manifest_of(result)[3]["standing"], "failed")
                self.assertIsNone(manifest_of(result)[3]["outcome_id"])

    def test_unmodeled_outcome_is_unresolved(self) -> None:
        unmodeled = placed(2, D, fact="unmodeled", policy_identity="policy-synthetic-unmodeled")
        result = self.derived([unmodeled])
        self.assertEqual(manifest_of(result)[2], {"record_id": "2", "selection_id": "502", "outcome_id": "8002",
                                                  "standing": "unresolved", "processor_version": V,
                                                  "policy_identity": "policy-synthetic-unmodeled"})
        self.assertEqual((result.header.primary_state, result.header.evidence_conditions), ("unresolved", ()))
        self.assertEqual(result.header.fallback_timezone_identities, ("policy-synthetic-unmodeled",))
        result = self.derived([series(1, [(at(D, 8), 72)]), unmodeled])
        self.assertEqual(standings(result), {1: "contributing", 2: "unresolved"})
        self.assertEqual((result.header.primary_state, result.header.evidence_conditions), ("partial", ()))
        # Its origin is not an available origin, and its body is never read.
        result = self.derived([series(1, [(at(D, 8), 72)]), placed(3, D, fact="unmodeled", origin=ORIGIN_B)])
        self.assertEqual(standings(result), {1: "contributing", 3: "unresolved"})
        self.assertEqual(result.header.evidence_conditions, ())

    def test_other_records_are_placed_by_their_last_revision(self) -> None:
        anchor = series(1, [(at(D, 8), 72)])
        for fact in ("failed", "failed-after-quarantine", "quarantine", "policy-pending", "unmodeled", "conflict"):
            with self.subTest(fact):
                later = placed(2, D + DAY, D + 2 * DAY, fact=fact)
                self.assertEqual(standings(self.derived([anchor, later])), {1: "contributing"})
                touching = placed(2, D - DAY, D, fact=fact)
                self.assertIn(2, standings(self.derived([anchor, touching])))
                # Placement is enough: its last revision need not have a sample dated D.
                quiet = other(2, fact, rev(2, [(at(D - DAY, 20), 61)], end=at(D, 2)))
                self.assertEqual((quiet.last_revision.first_date, quiet.last_revision.last_date), (D - DAY, D))
                self.assertIn(2, standings(self.derived([anchor, quiet])))
                self.assertIn(2, standings(self.derived([anchor, quiet], local_date=D - DAY)))
                self.assertNotIn(2, standings(self.derived([anchor, quiet], local_date=D + DAY)))
        # A failed record whose older outcome spans D and whose last revision spans D+1 is placed on D+1 only (settles).
        older = spanning(1, D)
        newer = spanning(1, D + DAY, outcome_id=9999)
        failed = dataclasses.replace(other(1, "failed-after-revision", older), last_revision=newer)
        self.assertEqual((failed.outcome.first_date, failed.last_revision.first_date), (D, D + DAY))
        result = self.derived([failed])
        self.assertEqual((standings(result), result.header.primary_state), ({}, "missing"))
        result = self.derived([failed], local_date=D + DAY)
        self.assertEqual((standings(result), result.header.primary_state), ({1: "failed"}, "failed"))
        # The same for an older Quarantine or Unmodeled outcome: the outcome has no span, the last revision places it.
        for kind in ("quarantine", "unmodeled"):
            record = dataclasses.replace(placed(1, D + DAY, fact=kind), job_failed=True)
            self.assertEqual(standings(self.derived([record])), {})
            self.assertEqual(standings(self.derived([record], local_date=D + DAY)), {1: "failed"})


# ---- R8 ----

class R8ResolvingAndPlacing(Checks):
    def test_dated_sample_belongs_to_its_local_date(self) -> None:
        # One series across UTC midnight at +00:00.
        first = series(1, [(at(D, 22, 30), 70), (at(D, 23, 30), 72), (at(D + DAY, 0, 30), 90), (at(D + DAY, 1, 30), 94)])
        # At +05:00, D 18:30Z is D 23:30 local and D 19:30Z is D+1 00:30 local.
        second = series(2, [(at(D, 18, 30), 60), (at(D, 19, 30), 61)], start=at(D, 18), end=at(D, 20),
                        offset="+05:00")
        self.assertEqual([s["local_date"] for s in json.loads(second.outcome.body_bytes)["samples"]],
                         [D.isoformat(), (D + DAY).isoformat()])
        result = self.derived([first, second])
        self.assertEqual(value_of(result), (3, 70 + 72 + 60, 60, 72))
        self.assertEqual(standings(result), {1: "contributing", 2: "contributing"})
        result = self.derived([first, second], local_date=D + DAY)
        self.assertEqual(value_of(result), (3, 90 + 94 + 61, 61, 94))
        self.assertEqual(standings(result), {1: "contributing", 2: "contributing"})
        self.assertEqual(standings(self.derived([first, second], local_date=D - DAY)), {})

    def test_resolution_on_one_date_is_placed_there(self) -> None:
        first = series(1, [(at(D, 8), 72), (at(D, 9), 80)])
        second = series(2, [(at(D, 8), 72)])
        third = series(3, [(at(D + DAY, 8), 70)])
        fourth = series(4, [(at(D + DAY, 8), 71)])
        evidence = [first, second, third, fourth]
        result = self.derived(evidence)
        self.assertEqual(standings(result), {1: "contributing", 2: "contributing"})
        self.assertEqual(value_of(result), (2, 152, 72, 80))
        self.assertEqual(groups_of(result), (1, 2))
        self.assertEqual(result.header.evidence_conditions, ("duplicate-grouped",))
        result = self.derived(evidence, local_date=D + DAY)
        self.assertEqual(standings(result), {3: "unresolved", 4: "unresolved"})
        self.assertEqual(result.header.evidence_conditions, ("equal-time-conflict",))
        result = self.derived(evidence, local_date=D - DAY)
        self.assertEqual(standings(result), {})

    def test_undated_sample_makes_its_record_unallocatable(self) -> None:
        record = undated_series(1)
        samples = json.loads(record.outcome.body_bytes)["samples"]
        self.assertEqual([s.get("local_date") for s in samples], [(D - DAY).isoformat(), D.isoformat(), None])
        self.assertEqual((record.outcome.first_date, record.outcome.last_date), (D - DAY, D + DAY))
        neighbour = series(2, [(at(D, 9), 80)])
        for day in (D - DAY, D, D + DAY):
            with self.subTest(day=day.isoformat()):
                result = self.derived([record, neighbour], local_date=day)
                self.assertEqual(standings(result)[1], "unresolved")
                self.assertIn("unallocatable-interval", result.header.evidence_conditions)
                self.assertNotIn("equal-time-conflict", result.header.evidence_conditions)
        result = self.derived([record, neighbour])
        self.assertEqual(standings(result), {1: "unresolved", 2: "contributing"})
        self.assertEqual(value_of(result), (1, 80, 80, 80))
        self.assertEqual(result.header.primary_state, "partial")
        self.assertEqual(standings(self.derived([record], local_date=D - 2 * DAY)), {})
        # A series whose only sample is undated is still unallocatable on every date of its span.
        lone = series(3, [(at(D, 22, 30), 75)], start=at(D, 22), end=at(D + DAY, 1), offset="+00:00",
                      end_offset="+03:00")
        self.assertNotIn("local_date", json.loads(lone.outcome.body_bytes)["samples"][0])
        for day in (D, D + DAY):
            self.assertEqual(standings(self.derived([lone], local_date=day)), {3: "unresolved"})
        # An undated sample is resolved with the rest: a dated sample at its instant is not counted alone.
        twin = series(4, [(at(D, 22, 30), 75), (at(D, 7), 66)])
        result = self.derived([record, twin])
        self.assertEqual(standings(result), {1: "unresolved", 4: "unresolved"})
        self.assertEqual(result.header.evidence_conditions, ("unallocatable-interval",))
        self.assertIsNone(result.body_bytes)
        rival = series(4, [(at(D, 22, 30), 76), (at(D, 7), 66)])
        result = self.derived([record, rival])
        self.assertEqual(standings(result), {1: "unresolved", 4: "unresolved"})
        self.assertEqual(result.header.evidence_conditions, ("equal-time-conflict", "unallocatable-interval"))

    def test_cross_date_group_is_unallocatable_on_its_candidate_dates(self) -> None:
        evidence, policies = cross_date_window()
        result = self.derived(evidence, policies)
        self.assertEqual(standings(result), {1: "unresolved", 4: "contributing"})
        self.assertEqual(result.header.evidence_conditions, ("unallocatable-interval",))
        # Neither member counts, and record 1's other sample is withheld with it.
        self.assertEqual(value_of(result), (1, 66, 66, 66))
        result = self.derived(evidence, policies, local_date=D + DAY)
        self.assertEqual(standings(result), {2: "unresolved"})
        self.assertEqual(result.header.evidence_conditions, ("unallocatable-interval",))
        # One origin across a change of offset: the first series spans D and D+1, so it is unallocatable on D+1 too,
        # where it has no sample.
        evidence, _ = cross_date_window(travel=True)
        self.assertEqual((evidence[0].outcome.first_date, evidence[0].outcome.last_date), (D, D + DAY))
        result = self.derived(evidence)
        self.assertEqual(standings(result), {1: "unresolved", 4: "contributing"})
        result = self.derived(evidence, local_date=D + DAY)
        self.assertEqual(standings(result), {1: "unresolved", 2: "unresolved"})
        self.assertEqual(result.header.evidence_conditions, ("unallocatable-interval",))
        self.assertEqual(standings(self.derived(evidence, local_date=D + 2 * DAY)), {})

    def test_cross_date_tie_reports_both_conditions(self) -> None:
        for travel in (False, True):
            with self.subTest(travel=travel):
                evidence, policies = cross_date_window(tie=True, travel=travel)
                result = self.derived(evidence, policies)
                self.assertEqual(standings(result), {1: "unresolved", 4: "contributing"})
                self.assertEqual(result.header.evidence_conditions, ("equal-time-conflict", "unallocatable-interval"))
                result = self.derived(evidence, policies, local_date=D + DAY)
                self.assertEqual(result.header.evidence_conditions, ("equal-time-conflict", "unallocatable-interval"))
        # A tie whose members share one date reports only the tie.
        result = self.derived([series(1, [(at(D, 21), 72)]), series(2, [(at(D, 21), 73)]), series(4, [(at(D, 9), 66)])])
        self.assertEqual(result.header.evidence_conditions, ("equal-time-conflict",))

    def test_window_observations_are_resolved_together(self) -> None:
        evidence = [
            series(1, [(at(D - 2 * DAY, 8), 60), (at(D, 8), 72)], start=at(D - 2 * DAY, 7)),
            series(2, [(at(D + 2 * DAY, 13), 75), (at(D + 2 * DAY, 13), 75)], origin=ORIGIN_B),
            series(3, [(at(D, 23), 70)]),
            series(4, [(at(D + DAY, 0), 70)], offset="+05:00", origin=ORIGIN_B),
            series(5, [(at(D, 8), 99)], origin=ORIGIN_C),
            placed(6, D, fact="failed"),
            undated_series(7),
            series(8, [(at(D, 23), 70)], origin=ORIGIN_B, offset="+05:00"),
        ]
        policies = [policy(10, [ORIGIN_A], None, D), policy(11, [ORIGIN_B], D + DAY, None)]
        expect = model(D, evidence, policies)
        with spying("resolve") as calls:
            self.derived(evidence, policies)
        self.assertEqual(len(calls), 1)
        given = calls[0][0]
        self.assertTrue(all(type(item) is Observation for item in given))
        self.assertTrue(all(type(item.value) is int and type(item.instant_ns) is int for item in given))
        self.assertEqual(sorted((o.record_id, o.index, o.source_system_kind, o.origin, o.instant_ns, o.value)
                                for o in given), sorted(expect.observations))
        # Samples dated D-2 and D+2 of admitted records are among them; excluded and failed records' are not.
        self.assertIn((1, 0), {(o.record_id, o.index) for o in given})
        self.assertIn((2, 1), {(o.record_id, o.index) for o in given})
        self.assertNotIn(5, {o.record_id for o in given})
        self.assertNotIn(6, {o.record_id for o in given})
        # A sample dated outside the window is resolved too (settles). One undated sample (start +00:00, end +03:00)
        # and one dated D+4 share 2026-01-19T22:30:00Z: they tie, so both records are attributed to D.
        instant = at(D + 4 * DAY, 22, 30)
        undated = series(21, [(instant, 72)], start=at(D, 12), end=at(D + 5 * DAY, 1), offset="+00:00",
                         end_offset="+03:00")
        later = series(22, [(instant, 73)], start=at(D, 12), end=at(D + 5 * DAY, 1), offset="+00:00")
        self.assertNotIn("local_date", json.loads(undated.outcome.body_bytes)["samples"][0])
        self.assertEqual(json.loads(later.outcome.body_bytes)["samples"][0]["local_date"], (D + 4 * DAY).isoformat())
        with spying("resolve") as boundary:
            result = self.derived([undated, later])
        self.assertEqual(sorted((o.record_id, o.index) for o in boundary[0][0]), [(21, 0), (22, 0)])
        self.assertEqual(standings(result), {21: "unresolved", 22: "unresolved"})
        self.assertEqual(result.header.evidence_conditions, ("equal-time-conflict", "unallocatable-interval"))
        # With one value, the two are a group across dates: still both unallocatable on D, with no tie.
        same = series(22, [(instant, 72)], start=at(D, 12), end=at(D + 5 * DAY, 1), offset="+00:00")
        result = self.derived([undated, same])
        self.assertEqual(standings(result), {21: "unresolved", 22: "unresolved"})
        self.assertEqual(result.header.evidence_conditions, ("unallocatable-interval",))
        # The sample dated D+4 takes part only if its record is admitted on D+4 (Operator, 2026-11-28).
        a = series(21, [(instant, 72)], start=at(D, 12), end=at(D + 5 * DAY, 1), offset="+00:00", end_offset="+03:00",
                   origin=ORIGIN_A)
        b = series(22, [(instant, 73)], start=at(D, 12), end=at(D + 5 * DAY, 1), offset="+00:00", origin=ORIGIN_B)
        cases = {
            # Astra's counterexample: policy 11 selects only A, with open bounds. B is excluded on D+4.
            "open single-origin policy": ([policy(11, [ORIGIN_A])], [21], ("unallocatable-interval",)),
            # A policy that covers D+4 and selects B admits it there: the tie counts against A on D.
            "B selected on D+4": ([policy(11, [ORIGIN_A], None, D + DAY), policy(13, [ORIGIN_B], D + 2 * DAY, None)],
                                  [21, 22], ("equal-time-conflict", "unallocatable-interval")),
            # A combining policy covering D+4 admits nobody there, as on a window date.
            "combining policy on D+4": ([policy(11, [ORIGIN_A], None, D + DAY),
                                         policy(12, [ORIGIN_A, ORIGIN_B], D + 2 * DAY, None)],
                                        [21], ("unallocatable-interval",)),
            # No policy covers D+4, and B is admitted on no window date: B is left out.
            "no policy on D+4": ([policy(11, [ORIGIN_A], None, D + 2 * DAY)], [21], ("unallocatable-interval",)),
        }
        # B is admitted on D-2 under policy 10, but policy 11, which covers D+4, excludes it there: the policy covering
        # the sample's own date decides, not admission elsewhere in the window.
        wide_b = series(22, [(instant, 73)], start=at(D - 2 * DAY, 12), end=at(D + 5 * DAY, 1), offset="+00:00",
                        origin=ORIGIN_B)
        self.assertEqual((wide_b.outcome.first_date, wide_b.outcome.last_date), (D - 2 * DAY, D + 5 * DAY))
        result = self.derived([a, wide_b], [policy(10, [ORIGIN_B], None, D - DAY), policy(11, [ORIGIN_A], D, None)])
        self.assertEqual(standings(result), {21: "unresolved"})
        self.assertEqual(result.header.evidence_conditions, ("unallocatable-interval",))
        self.assertEqual(result, self.derived([a], [policy(10, [ORIGIN_B], None, D - DAY),
                                                    policy(11, [ORIGIN_A], D, None)]))
        for name, (policies_here, resolved, conditions) in cases.items():
            with self.subTest(name):
                alone = self.derived([a], policies_here)
                with spying("resolve") as calls:
                    result = self.derived([a, b], policies_here)
                self.assertEqual(sorted({o.record_id for o in calls[0][0]}), resolved)
                self.assertEqual(standings(result), {21: "unresolved"})
                self.assertEqual(result.header.evidence_conditions, conditions)
                if resolved == [21]:
                    # An excluded origin never affects a summary.
                    self.assertEqual(result, alone)
        # A group across midnight is one resolution, seen once: records 3 (on D, A) and 8 (on D+1, B) share it.
        shared = [res for res in expect.resolutions if {m[0] for m in res.members} == {3, 8}]
        self.assertEqual(len(shared), 1)
        self.assertIsNone(shared[0].placed_on)


# ---- R9 ----

class R9RevisionRecordsOnTheDate(Checks):
    def test_group_contributes_once(self) -> None:
        first = series(1, [(at(D, 8), 72), (at(D, 9), 80)])
        second = series(2, [(at(D, 8), 72), (at(D, 10), 90)])
        result = self.derived([first, second])
        self.assertEqual(value_of(result), (3, 242, 72, 90))
        self.assertEqual(groups_of(result), (1, 2))
        self.assertEqual(result.header.evidence_conditions, ("duplicate-grouped",))
        third = series(3, [(at(D, 8), 72)])
        result = self.derived([first, second, third])
        self.assertEqual(value_of(result), (3, 242, 72, 90))
        self.assertEqual(groups_of(result), (1, 3))
        # A group inside one record counts once and shows only in the body.
        inside = series(4, [(at(D, 8), 72), (at(D, 8), 72), (at(D, 9), 75)])
        result = self.derived([inside])
        self.assertEqual(value_of(result), (2, 147, 72, 75))
        self.assertEqual(groups_of(result), (1, 2))
        self.assertEqual((result.header.primary_state, result.header.evidence_conditions), ("measured", ()))

    def test_tied_record_is_unresolved_on_the_tie_date(self) -> None:
        first = series(1, [(at(D, 8), 72), (at(D, 9), 80)])
        second = series(2, [(at(D, 8), 73)])
        third = series(3, [(at(D, 11), 64)])
        result = self.derived([first, second, third])
        self.assertEqual(standings(result), {1: "unresolved", 2: "unresolved", 3: "contributing"})
        self.assertEqual((result.header.primary_state, result.header.evidence_conditions), ("partial",
                                                                                           ("equal-time-conflict",)))
        self.assertEqual(value_of(result), (1, 64, 64, 64))
        # A tie inside one record, and a majority that does not win.
        inside = series(4, [(at(D, 8), 72), (at(D, 8), 73), (at(D, 9), 80)])
        self.assertEqual(standings(self.derived([inside, third])), {4: "unresolved", 3: "contributing"})
        majority = [series(1, [(at(D, 8), 72)]), series(2, [(at(D, 8), 72)]), series(5, [(at(D, 8), 73)])]
        result = self.derived(majority)
        self.assertEqual(standings(result), {1: "unresolved", 2: "unresolved", 5: "unresolved"})
        self.assertIsNone(result.body_bytes)

    def test_tie_withholds_the_whole_record_on_that_date(self) -> None:
        first = series(1, [(at(D, hour), 59 + hour) for hour in range(1, 11)])
        second = series(2, [(at(D, 5), 99)])
        third = series(3, [(at(D, 3), 62), (at(D, 12), 50)])
        result = self.derived([first, second, third])
        self.assertEqual(standings(result), {1: "unresolved", 2: "unresolved", 3: "contributing"})
        # Only record 3's samples count: its own, and the group it shares with record 1.
        self.assertEqual(value_of(result), (2, 112, 50, 62))
        self.assertEqual(groups_of(result), (1, 2))
        self.assertEqual(result.header.evidence_conditions, ("equal-time-conflict",))

    def test_tie_on_another_date_leaves_the_record_contributing(self) -> None:
        first = series(1, [(at(D, 8), 72), (at(D + DAY, 8), 80)])
        self.assertEqual((first.outcome.first_date, first.outcome.last_date), (D, D + DAY))
        second = series(2, [(at(D + DAY, 8), 81)])
        result = self.derived([first, second])
        self.assertEqual(standings(result), {1: "contributing"})
        self.assertEqual((value_of(result), result.header.primary_state, result.header.evidence_conditions),
                         ((1, 72, 72, 72), "measured", ()))
        result = self.derived([first, second], local_date=D + DAY)
        self.assertEqual(standings(result), {1: "unresolved", 2: "unresolved"})

    def test_group_counts_while_any_member_record_contributes(self) -> None:
        first = series(1, [(at(D, 8), 72), (at(D, 9), 80)])
        second = series(2, [(at(D, 9), 80), (at(D, 10), 90)])
        third = series(3, [(at(D, 8), 73)])
        result = self.derived([first, second, third])
        self.assertEqual(standings(result), {1: "unresolved", 2: "contributing", 3: "unresolved"})
        self.assertEqual(value_of(result), (2, 170, 80, 90))
        self.assertEqual(groups_of(result), (1, 2))
        # One contributing record in the group: not duplicate-grouped.
        self.assertEqual(result.header.evidence_conditions, ("equal-time-conflict",))
        # A group whose member records are all unresolved does not count.
        fourth = series(4, [(at(D, 9), 80), (at(D, 11), 50)])
        fifth = series(5, [(at(D, 11), 51)])
        sixth = series(6, [(at(D, 13), 64)])
        result = self.derived([first, third, fourth, fifth, sixth])
        self.assertEqual(standings(result), {1: "unresolved", 3: "unresolved", 4: "unresolved", 5: "unresolved",
                                             6: "contributing"})
        self.assertEqual(value_of(result), (1, 64, 64, 64))
        self.assertEqual(groups_of(result), (0, 0))

    def test_record_without_samples_on_the_date_is_not_attributed(self) -> None:
        earlier = series(1, [(at(D - DAY, 21), 61)], end=at(D, 2))
        self.assertEqual((earlier.outcome.first_date, earlier.outcome.last_date), (D - DAY, D))
        empty = series(2, [], start=at(D, 8), end=at(D, 9))
        result = self.derived([earlier, empty])
        self.assertEqual(standings(result), {})
        self.assertEqual(result.header.primary_state, "missing")
        result = self.derived([earlier, empty, series(3, [(at(D, 10), 70)])])
        self.assertEqual(standings(result), {3: "contributing"})
        self.assertEqual(result.header.primary_state, "measured")
        self.assertEqual(standings(self.derived([earlier, empty], local_date=D - DAY)), {1: "contributing"})
        # When D is selection-unresolved, every usable record placed there is attributed, with or without samples.
        result = self.derived([earlier, empty, series(4, [(at(D, 10), 70)], origin=ORIGIN_B)])
        self.assertEqual(standings(result), {1: "unresolved", 2: "unresolved", 4: "unresolved"})


# ---- R10 ----

class R10Value(Checks):
    def test_value_is_exact_sum_count_min_max(self) -> None:
        first = series(1, [(at(D, 1), 1), (at(D, 2), 300), (at(D, 3), 72), (at(D, 4), 72), (at(D, 5), 150)])
        second = series(2, [(at(D, 6), 2), (at(D, 7), 299)])
        result = self.derived([first, second])
        self.assertEqual(value_of(result), (7, 1 + 300 + 72 + 72 + 150 + 2 + 299, 1, 300))
        self.assertEqual(groups_of(result), (0, 0))
        self.assertEqual(value_of(self.derived([second])), (2, 301, 2, 299))
        self.assertEqual(value_of(self.derived([series(3, [(at(D, 6), 133)])])), (1, 133, 133, 133))

    def test_no_interpolation_or_time_weighting(self) -> None:
        samples = [(at(D, 0, 0, 0), 60), (at(D, 0, 0, 1), 61), (at(D, 0, 0, 2), 62), (at(D, 18), 200),
                   (at(D, 19), 100), (at(D, 19, 0, 0, 1), 101)]
        result = self.derived([series(1, samples)])
        self.assertEqual(value_of(result), (6, 584, 60, 200))
        self.assertEqual(sorted(body_of(result)), ["duplicate_group_members", "duplicate_groups",
                                                   "maximum_beats_per_minute", "minimum_beats_per_minute",
                                                   "sample_count", "sum_beats_per_minute"])
        # A sample far from the rest adds exactly its value and one to the count.
        result = self.derived([series(1, samples + [(at(D, 23, 59, 59), 90)])])
        self.assertEqual(value_of(result), (7, 674, 60, 200))
        # Two sparse samples weigh the same as two dense ones.
        sparse = self.derived([series(1, [(at(D, 0), 60), (at(D, 23), 120)])])
        dense = self.derived([series(1, [(at(D, 0), 60), (at(D, 0, 0, 0, 1), 120)])])
        self.assertEqual(value_of(sparse), value_of(dense))

    def test_value_exists_exactly_with_a_contributing_record(self) -> None:
        cases = {
            "nothing": ([], False),
            "only a tie": ([series(1, [(at(D, 8), 72)]), series(2, [(at(D, 8), 73)])], False),
            "only failed": ([placed(1, D, fact="failed")], False),
            "only unallocatable": ([undated_series(1)], False),
            "only selection-unresolved": ([series(1, [(at(D, 8), 72)]), series(2, [(at(D, 9), 72)], origin=ORIGIN_B)],
                                          False),
            "one sample": ([series(1, [(at(D, 8), 72)])], True),
            "one sample among others": ([series(1, [(at(D, 8), 72)]), placed(2, D, fact="quarantine"),
                                         placed(3, D, fact="conflict")], True),
        }
        for name, (evidence, has_value) in cases.items():
            with self.subTest(name):
                result = self.derived(evidence)
                self.assertEqual(result.body_bytes is not None, has_value)
                self.assertEqual("contributing" in standings(result).values(), has_value)
        for number, (evidence, policies) in enumerate(generated_windows()[:40]):
            if model(D, evidence, policies).pending:
                continue
            with self.subTest(window=number):
                result = self.derived(evidence, policies)
                self.assertEqual(result.body_bytes is not None, "contributing" in standings(result).values())


# ---- R11 ----

class R11Body(Checks):
    def test_body_layout_is_exact(self) -> None:
        evidence = [
            series(1, [(at(D, 1), 52), (at(D, 2), 141), (at(D, 3), 72), (at(D, 4), 90)]),
            series(2, [(at(D, 3), 72), (at(D, 5), 60)]),
            series(3, [(at(D, 6), 66), (at(D, 6), 66), (at(D, 6), 66)]),
        ]
        result = self.derived(evidence)
        expected = (b'{"duplicate_group_members":5,"duplicate_groups":2,"maximum_beats_per_minute":141,'
                    b'"minimum_beats_per_minute":52,"sample_count":6,"sum_beats_per_minute":481}')
        self.assertEqual(result.body_bytes, expected)
        self.assertEqual(result.header.body_sha256, sha(expected))
        self.assertIn(('"body_sha256":"%s"' % sha(expected)).encode(), result.header_bytes)

    def test_body_numbers_are_exact_integers(self) -> None:
        start = at(D, 1)
        samples = [(start + k * NS, 299) for k in range(20_000)]
        result = self.derived([series(1, samples)])
        self.assertEqual(result.body_bytes, b'{"duplicate_group_members":0,"duplicate_groups":0,'
                                            b'"maximum_beats_per_minute":299,"minimum_beats_per_minute":299,'
                                            b'"sample_count":20000,"sum_beats_per_minute":5980000}')

        def refuse(text):
            raise AssertionError(f"not an integer: {text}")

        values = json.loads(result.body_bytes, parse_float=refuse, parse_constant=refuse)
        self.assertTrue(all(type(value) is int and 0 <= value < 2**53 for value in values.values()))

    def test_no_body_without_a_value(self) -> None:
        cases = {
            "missing": [],
            "unresolved": [series(1, [(at(D, 8), 72)]), series(2, [(at(D, 8), 73)])],
            "failed": [placed(1, D, fact="failed")],
            "quarantined": [placed(1, D, fact="quarantine")],
            "policy-pending": [placed(1, D, fact="policy-pending")],
        }
        for state, evidence in cases.items():
            with self.subTest(state):
                result = self.derived(evidence)
                self.assertEqual(result.header.primary_state, state)
                self.assertIsNone(result.body_bytes)
                self.assertIsNone(result.header.body_sha256)
                self.assertIn(b'"body_sha256":null', result.header_bytes)


# ---- R12 ----

class R12Summary(Checks):
    def test_summary_is_built_through_summary_contract(self) -> None:
        parameters = inspect.signature(derive_heart_rate_summary).parameters
        self.assertEqual(list(parameters), ["local_date", "processor_version", "evidence", "policies", "positions"])
        self.assertTrue(all(p.kind is inspect.Parameter.KEYWORD_ONLY and p.default is inspect.Parameter.empty
                            for p in parameters.values()))
        evidence, policies = rich_window()
        with spying("build_summary") as calls:
            result = derive(evidence, policies)
        self.assertTrue(calls)
        kwargs, returned = calls[-1]
        self.assertIs(result, returned)
        # decode_summary calls build_summary itself, so the summary is checked once the spy is gone.
        self.check_summary(result, model(D, evidence, policies), D, POSITIONS)
        self.assertEqual({key: kwargs[key] for key in ("measure", "record_type", "local_date", "derivation_version",
                                                       "processor_version", "source_selection_policy")},
                         {"measure": MEASURE, "record_type": RECORD_TYPE, "local_date": D,
                          "derivation_version": DERIVATION_VERSION, "processor_version": V,
                          "source_selection_policy": 20})
        self.assertEqual(sorted(kwargs["positions"], key=lambda p: p.installation_id),
                         sorted(POSITIONS, key=lambda p: p.installation_id))
        # The same facts given to summary-contract@1 directly build an equal summary.
        expect = model(D, evidence, policies)
        direct = summary_contract.build_summary(
            measure="heart-rate-summary", record_type="heart-rate", local_date=D,
            derivation_version="derive-heart-rate-summary@1", processor_version=V, source_selection_policy=20,
            evidence=[summary_contract.EvidenceEntry(*entry) for entry in expect.entries],
            reported_conditions=expect.reported, positions=POSITIONS, body=enc(expect.body))
        self.assertEqual(result, direct)

    def test_primary_state_follows_summary_contract(self) -> None:
        contributing = series(1, [(at(D, 8), 72)])
        cases = {
            "measured": [contributing],
            "partial": [contributing, placed(2, D, fact="quarantine")],
            "missing": [],
            "failed": [placed(2, D, fact="failed"), placed(3, D, fact="quarantine"), placed(4, D, fact="unmodeled")],
            "quarantined": [placed(3, D, fact="quarantine"), placed(4, D, fact="policy-pending"),
                            placed(5, D, fact="conflict")],
            "policy-pending": [placed(4, D, fact="policy-pending"), placed(5, D, fact="unmodeled")],
            "unresolved": [placed(5, D, fact="conflict")],
        }
        for state, evidence in cases.items():
            with self.subTest(state):
                self.assertEqual(self.derived(evidence).header.primary_state, state)
        for name, evidence in (("tie", [series(1, [(at(D, 8), 72)]), series(2, [(at(D, 8), 73)])]),
                               ("unallocatable", [undated_series()]), ("unmodeled", [placed(5, D, fact="unmodeled")])):
            with self.subTest(name):
                self.assertEqual(self.derived(evidence).header.primary_state, "unresolved")

    def test_conditions_are_reported_exactly_with_their_evidence(self) -> None:
        evidence, policies = rich_window()
        result = self.derived(evidence, policies)
        self.assertEqual(standings(result), {1: "unresolved", 2: "contributing", 3: "unresolved", 4: "unresolved",
                                             6: "failed", 7: "quarantined", 8: "unresolved", 9: "in-conflict",
                                             10: "policy-pending"})
        self.assertEqual(result.header.evidence_conditions, ("equal-time-conflict", "source-conflict",
                                                             "unallocatable-interval"))
        cases = (
            ([series(1, [(at(D, 8), 72)]), series(2, [(at(D, 9), 72)], origin=ORIGIN_B)], ("selection-unresolved",)),
            ([series(1, [(at(D, 8), 72)]), series(2, [(at(D, 8), 73)])], ("equal-time-conflict",)),
            ([undated_series()], ("unallocatable-interval",)),
            ([series(1, [(at(D, 8), 72)]), series(2, [(at(D, 8), 72)])], ("duplicate-grouped",)),
            ([placed(1, D, fact="conflict"), series(2, [(at(D, 8), 72)])], ("source-conflict",)),
            ([placed(1, D, fact="unmodeled")], ()),
            ([series(1, [(at(D, 8), 72)]), placed(2, D, fact="quarantine", policy_identity="policy-synthetic-q")], ()),
            # A tie on a neighbouring date reports nothing on D.
            ([series(1, [(at(D, 8), 72)]), series(2, [(at(D + DAY, 8), 72)]), series(3, [(at(D + DAY, 8), 73)])], ()),
        )
        for number, (evidence, conditions) in enumerate(cases):
            with self.subTest(case=number):
                self.assertEqual(self.derived(evidence).header.evidence_conditions, conditions)
        # A contributing revision attributed through a Fallback Timezone Policy: inferred-attribution.
        inferred = series(1, [(at(D, 8), 72)], offset=None, fallback=(UTC_FALLBACK,))
        self.assertNotEqual(inferred.outcome.policy_identity, "none")
        result = self.derived([inferred])
        self.assertEqual(result.header.evidence_conditions, ("inferred-attribution",))
        self.assertEqual(result.header.fallback_timezone_identities, (inferred.outcome.policy_identity,))
        result = self.derived([inferred, series(2, [(at(D, 8), 73)])])
        self.assertEqual(result.header.evidence_conditions, ("equal-time-conflict",))

    def test_duplicate_grouped_needs_two_contributing_records(self) -> None:
        inside = series(1, [(at(D, 8), 72), (at(D, 8), 72)])
        result = self.derived([inside])
        self.assertEqual((groups_of(result), result.header.evidence_conditions), ((1, 2), ()))
        across = [series(1, [(at(D, 8), 72)]), series(2, [(at(D, 8), 72)])]
        result = self.derived(across)
        self.assertEqual((groups_of(result), result.header.evidence_conditions), ((1, 2), ("duplicate-grouped",)))
        # One member record unresolved by a tie elsewhere on D.
        withheld = [series(1, [(at(D, 8), 72), (at(D, 9), 60)]), series(2, [(at(D, 8), 72)]),
                    series(3, [(at(D, 9), 61)])]
        result = self.derived(withheld)
        self.assertEqual(standings(result), {1: "unresolved", 2: "contributing", 3: "unresolved"})
        self.assertEqual((groups_of(result), result.header.evidence_conditions), ((1, 2), ("equal-time-conflict",)))
        # Two contributing records in a group inside each: still none across records.
        result = self.derived([inside, series(2, [(at(D, 9), 72), (at(D, 9), 72)])])
        self.assertEqual((groups_of(result), result.header.evidence_conditions), ((2, 4), ()))

    def test_header_names_the_applicable_policy(self) -> None:
        evidence = [series(1, [(at(D, 8), 72)])]
        for policies, named in (
            ([policy(10, [ORIGIN_A], D, D)], 10),
            ([policy(2**70, [ORIGIN_A])], 2**70),
            ([policy(11, [ORIGIN_B], None, D)], 11),
            ([policy(12, [ORIGIN_A, ORIGIN_B], D - DAY, D + DAY)], 12),
            ([policy(13, [ORIGIN_A], D + DAY, None)], None),
            ([policy(13, [ORIGIN_A], D + DAY, None), policy(14, [ORIGIN_C], None, D)], 14),
            ([], None),
        ):
            with self.subTest(policies=[p.policy_id for p in policies]):
                result = self.derived(evidence, policies)
                self.assertEqual(result.header.source_selection_policy, named)
                self.assertIn(b'"source_selection_policy":' + (b"null" if named is None else b'"%d"' % named),
                              result.header_bytes)

    def test_contributors_span_the_date(self) -> None:
        windows = [rich_window(), cross_date_window(), cross_date_window(travel=True)] + list(generated_windows())
        seen = 0
        for number, (evidence, policies) in enumerate(windows):
            expect = model(D, evidence, policies)
            if expect.pending:
                continue
            seen += sum(1 for entry in expect.entries if entry[3] == "contributing")
            with self.subTest(window=number):
                result = self.derived(evidence, policies)
                by_id = {record.record_id: record for record in evidence}
                for record_id, entry in manifest_of(result).items():
                    if entry["standing"] != "contributing":
                        continue
                    record = by_id[record_id]
                    self.assertTrue(record.outcome.first_date <= D <= record.outcome.last_date)
                    self.assertEqual(entry["outcome_id"], str(record.outcome.outcome_id))
                    self.assertEqual(entry["selection_id"], str(record.selection_id))
        self.assertGreater(seen, 30)

    def test_result_matches_reference_model_on_generated_windows(self) -> None:
        windows = generated_windows()
        stats = collections.Counter()
        for number, (evidence, policies) in enumerate(windows):
            expect = model(D, evidence, policies)
            if expect.pending:
                stats["pending"] += 1
                with self.subTest(window=number, pending=True):
                    self.refused(PENDING, evidence, policies)
                continue
            for entry in expect.entries:
                stats[entry[3]] += 1
            stats["groups"] += sum(1 for res in expect.counted if len(res.members) >= 2)
            stats["ties on D"] += sum(1 for res in expect.resolutions if res.tie and res.placed_on == D)
            stats["unplaced on D"] += len(expect.concerning)
            stats["cross-date"] += sum(1 for res in expect.resolutions if len(res.dated) >= 2)
            low, high = D - 2 * DAY, D + 2 * DAY
            outside = [res for res in expect.resolutions if len(res.members) >= 2
                       and any(not low <= when <= high for when in res.dated)]
            stats["outside the window"] += len(outside)
            stats["outside the window, on D"] += sum(1 for res in outside if res in expect.concerning)
            stats["undated"] += expect.undated
            stats["selection-unresolved D"] += D in expect.unsettled
            stats["policy on D"] += expect.policy is not None
            stats["value"] += expect.body is not None
            with self.subTest(window=number):
                self.derived(evidence, policies)
        # The generated windows exercise every rule.
        for name, least in (("contributing", 40), ("unresolved", 40), ("in-conflict", 5), ("failed", 5),
                            ("quarantined", 5), ("policy-pending", 3), ("groups", 10), ("ties on D", 5),
                            ("unplaced on D", 10), ("cross-date", 5), ("undated", 20), ("selection-unresolved D", 10),
                            ("policy on D", 20), ("value", 20), ("pending", 2),
                            ("outside the window", 30), ("outside the window, on D", 2)):
            self.assertGreaterEqual(stats[name], least, name)


# ---- R13 ----

class ScaleTimeout(BaseException):
    """Raised by the timer when the derivation runs past R13's limit."""


def scale_window():
    """Two origins, one sample per second for the five dates of the window, in hourly series: 864,000 samples.

    Every 97th sample repeats the instant and value before it, a group inside the series; in every eleventh series one
    sample repeats an instant with another value, a tie. Policies select A on D-2, D, and D+2 and B on D-1 and D+1."""
    rng = random.Random(41)
    evidence = []
    for number, origin in enumerate((ORIGIN_A, ORIGIN_B)):
        for hour in range(-48, 72):
            start = at(D) + hour * HOUR
            record_id = 1 + number * 1000 + hour + 48
            samples = [(start + second * NS, 50 + rng.randrange(40)) for second in range(3600)]
            for k in range(97, 3600, 97):
                samples[k] = samples[k - 1]
            if record_id % 11 == 0:
                samples[1800] = (samples[1799][0], samples[1799][1] + 1)
            evidence.append(series(record_id, samples, end=start + 3599 * NS, origin=origin))
    policies = [policy(1, [ORIGIN_A], D - 2 * DAY, D - 2 * DAY), policy(2, [ORIGIN_B], D - DAY, D - DAY),
                policy(3, [ORIGIN_A], D, D), policy(4, [ORIGIN_B], D + DAY, D + DAY),
                policy(5, [ORIGIN_A], D + 2 * DAY, D + 2 * DAY)]
    return evidence, policies


class R13Scale(Checks):
    def test_large_window_is_derived(self) -> None:
        evidence, policies = scale_window()
        self.assertEqual(sum(len(json.loads(r.outcome.body_bytes)["samples"]) for r in evidence), 864_000)
        expect = model(D, evidence, policies)
        timer = hasattr(signal, "setitimer") and hasattr(signal, "SIGALRM")
        if timer:
            def expire(signum, frame):
                raise ScaleTimeout(f"the derivation ran past {SCALE_LIMIT_SECONDS} s")
            previous = signal.signal(signal.SIGALRM, expire)
            signal.setitimer(signal.ITIMER_REAL, SCALE_LIMIT_SECONDS)
        try:
            started = time.perf_counter()
            result = derive(evidence, policies)
            elapsed = time.perf_counter() - started
        finally:
            if timer:
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, previous)
        self.assertLess(elapsed, SCALE_LIMIT_SECONDS)
        self.check_summary(result, expect, D, POSITIONS)
        self.assertEqual(len(expect.observations), 432_000)
        self.assertEqual(result.header.primary_state, "partial")
        self.assertEqual(result.header.evidence_conditions, ("equal-time-conflict",))
        body = body_of(result)
        self.assertGreater(body["sample_count"], 70_000)
        self.assertGreater(body["duplicate_groups"], 500)


# ---- R14 ----

class R14HealthDataFree(Checks):
    def captured(self, arguments: dict, stand_in: str | None) -> HeartRateSummaryFailure:
        # assertRaises clears the traceback, so the failure is caught by hand while its traceback is attached.
        # The stand-in "evidence_window" calls that operation instead of the derivation.
        window = stand_in == "evidence_window"
        context = refusing(stand_in) if stand_in and not window else contextlib.nullcontext([])
        with context as calls:
            try:
                if window:
                    evidence_window(**arguments)
                else:
                    derive(**arguments)
            except HeartRateSummaryFailure as failure:
                if stand_in and not window:
                    self.assertTrue(calls, "the stand-in was not called through its module")
                return failure
        self.fail("the operation did not raise HeartRateSummaryFailure")

    def check_failure(self, failure: HeartRateSummaryFailure, name: str, arguments: dict) -> None:
        self.assertIs(type(failure), HeartRateSummaryFailure)
        self.assertEqual((failure.args, failure.failure), ((name,), name))
        self.assertIsNone(failure.__cause__)
        self.assertIsNone(failure.__context__)
        for text in (str(failure), repr(failure), repr(failure.args), repr(vars(failure)),
                     "".join(traceback.format_exception(failure))):
            self.assert_marker_free(text)
        forbidden = input_objects(arguments)
        # The failure's own attributes, walked as structure, not only through their repr. Its traceback is not among
        # them, so the caller's frames are not walked.
        self.assertFalse(held(vars(failure), forbidden, set()), "an attribute of the failure holds input")
        self.assertFalse(held(failure.args, forbidden, set()), "the failure's arguments hold input")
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

    def check_cases(self, cases) -> None:
        for name, expected, arguments, stand_in in cases:
            with self.subTest(name, caller="none"):
                self.check_failure(self.captured(arguments, stand_in), expected, arguments)
            with self.subTest(name, caller="handling ValueError"):
                try:
                    raise ValueError(MARKER_ORIGIN, MARKER_TIME, marker_window())
                except ValueError:
                    failure = self.captured(arguments, stand_in)
                self.check_failure(failure, expected, arguments)
            with self.subTest(name, caller="handling JSONDecodeError"):
                try:
                    json.loads('{"origin": "%s", "time": "%s",}' % (MARKER_ORIGIN, MARKER_TIME))
                except json.JSONDecodeError:
                    failure = self.captured(arguments, stand_in)
                self.check_failure(failure, expected, arguments)

    def test_failures_carry_only_their_name(self) -> None:
        self.derived(**{key: value for key, value in marker_window().items()
                        if key in ("evidence", "policies", "positions", "local_date")})
        cases = [case for case in failure_cases() if case[3] is None]
        self.assertEqual({case[1] for case in cases}, {INVALID, UNSUPPORTED, PENDING})
        self.check_cases(cases)
        # The evidence window's refusals get the same checks, walker included.
        self.check_cases(window_failure_cases())

    def test_upstream_defect_is_invariant_violated(self) -> None:
        cases = [case for case in failure_cases() if case[3] is not None]
        self.check_cases(cases)
        evidence, policies = rich_window()
        for failure in ("summary-input-invalid", "summary-state-inconsistent", "summary-bytes-invalid"):
            with self.subTest(build_summary=failure):
                with refusing("build_summary", failure) as calls:
                    self.refused(VIOLATED, evidence, policies)
                self.assertEqual(calls, ["refused"])
        with self.subTest("resolve"):
            with refusing("resolve") as calls:
                self.refused(VIOLATED, evidence, policies)
            self.assertEqual(calls, ["refused"])
        # A refusal of the caller's positions is input-invalid, never a defect.
        self.refused(INVALID, evidence, policies, positions=())

    def test_reprs_carry_no_bodies_or_origins(self) -> None:
        body = b'{"samples":[{"beats_per_minute":217,"local_date":"2026-01-15","time":"' + MARKER_TIME.encode() + b'"}]}'
        outcome = Outcome(MARKER_OUTCOME, "revision", V, "none", D, D, body)
        values = [
            outcome,
            RecordEvidence(MARKER_RECORD, MARKER_SELECTION, MARKER_KIND, MARKER_ORIGIN, "projection", outcome, False,
                           outcome),
            RecordEvidence(MARKER_RECORD, MARKER_SELECTION, MARKER_KIND, MARKER_ORIGIN, "conflict", None, False,
                           outcome),
            SelectionPolicy(MARKER_POLICY, ((MARKER_KIND, MARKER_ORIGIN), (MARKER_KIND + "-b", MARKER_ORIGIN + "-b")),
                            D, None),
        ]
        for value in values:
            with self.subTest(type(value).__name__):
                for text in (repr(value), str(value)):
                    for marker in (MARKER_KIND, MARKER_ORIGIN, MARKER_TIME, MARKER_TIME[11:-1], "beats_per_minute",
                                   "samples", "217"):
                        self.assertNotIn(marker, text)
        failure = HeartRateSummaryFailure(INVALID)
        self.assertEqual((repr(failure), str(failure)), (f"HeartRateSummaryFailure('{INVALID}')", INVALID))


if __name__ == "__main__":
    unittest.main()
