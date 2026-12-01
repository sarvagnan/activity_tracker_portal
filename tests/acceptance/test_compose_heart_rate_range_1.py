"""Acceptance tests for `compose-heart-rate-range@1`.

Requirement numbers refer to `packs/compose-heart-rate-range-1.spec.md`. Every input is synthetic. Every valid daily
summary, whatever its date, state, evidence conditions, or figures, is written by the published
`derive_heart_rate_summary.derive_heart_rate_summary` from synthetic `projection/v1` Heart Rate records that the published
processor interprets. A record plan per fixture realizes it, and the fixture checks the derived state, conditions,
coverage, and figures against the plan. `summary_contract.build_summary` writes a hand-written body only for totals no
synthetic window can hold (above DERIVE_CAPACITY observations; in practice the totals near 2^53). Publication conditions
are attached by the caller and never need a hand-written summary. Forged and malformed summaries, including processor
and derivation versions the derive unit never writes, are built from derived ones with `dataclasses.replace`.

Expected results come from a short reference model in this file: the shared range result from the fixtures' own
facts, and the sample populations from the bodies' figures, never from the unit's output. Markers in figures, dates,
identities, and versions show that failures carry no input.
"""

from __future__ import annotations

import ast
import collections
import collections.abc
import contextlib
import copy
import dataclasses
import functools
import hashlib
import inspect
import json
import math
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
from fractions import Fraction
from pathlib import Path
from typing import Any, cast
from zoneinfo import ZoneInfo

from activity_tracker_portal import compose_heart_rate_range as unit
from activity_tracker_portal import (
    derive_heart_rate_summary,
    range_summary_contract,
    summary_contract,
)
from activity_tracker_portal.compose_heart_rate_range import (
    COMPOSITION_VERSION,
    FAILURES,
    MEASURE,
    RECORD_TYPE,
    SUPPORTED_DERIVATION_VERSIONS,
    HeartRateDay,
    HeartRateRange,
    HeartRateRangeFailure,
    SamplePopulation,
    compose_heart_rate_range,
)
from activity_tracker_portal.derive_heart_rate_summary import (
    Outcome,
    RecordEvidence,
    SelectionPolicy,
)
from activity_tracker_portal.interpret_heart_rate import PROCESSOR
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
    summarize_range,
)
from activity_tracker_portal.summary_contract import (
    Coverage,
    DeliveryPosition,
    EvidenceEntry,
    HealthSummary,
    SummaryContractFailure,
    build_summary,
)

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
THIS_FILE = os.path.realpath(__file__)
CONTRACT = json.loads(
    (ROOT / "governance/scopes/compose-heart-rate-range.1.json").read_text(encoding="utf-8")
)
EFFECTS = json.loads(
    (ROOT / "packs/compose-heart-rate-range-1.effects.json").read_text(encoding="utf-8")
)
SCOPE_MAP = (ROOT / "docs/governance/scope-map.md").read_text(encoding="utf-8")
POSITIVE = json.loads((ROOT / "projection/v1/vectors/positive.json").read_text(encoding="utf-8"))[
    "vectors"
]
HEART_RATE_VECTORS = {
    vector["name"]: vector for vector in POSITIVE if vector["record_type"] == "heart-rate"
}

V1 = "compose-heart-rate-range@1"
INVALID = "heart-rate-range-input-invalid"
UNSUPPORTED = "heart-rate-range-derivation-unsupported"
VIOLATED = "heart-rate-range-invariant-violated"
DERIVE_V1 = "derive-heart-rate-summary@1"
PROCESSOR_V1 = "interpret-heart-rate@1"
SUMMARY_V1 = "summary-contract@1"
RANGE_V1 = "range-summary-contract@1"
HR_MEASURE = "heart-rate-summary"
HR_RECORD_TYPE = "heart-rate"

DAY = timedelta(days=1)
D = date(2026, 1, 15)
TODAY = date(2026, 11, 28)
SEED = 20261201
LIMIT = 2**53 - 1
RECEIPT = datetime(2026, 1, 16, 6, 0, 0, 250_000, tzinfo=UTC)
POSITIONS = (
    DeliveryPosition("installation-synthetic-a", 41, RECEIPT, RECEIPT + timedelta(seconds=3)),
)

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
VALUED_STATES = ("measured", "partial")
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
PERIOD_KIND_NAMES = (
    "last-7-dates",
    "last-30-dates",
    "last-90-dates",
    "last-year",
    "calendar-year",
    "calendar-month",
    "iso-week",
    "custom",
)
BODY_KEYS = (
    "duplicate_group_members",
    "duplicate_groups",
    "maximum_beats_per_minute",
    "minimum_beats_per_minute",
    "sample_count",
    "sum_beats_per_minute",
)
POPULATION_FIELDS = [
    "sample_count",
    "sum_beats_per_minute",
    "mean_beats_per_minute",
    "minimum_beats_per_minute",
    "maximum_beats_per_minute",
    "duplicate_groups",
    "duplicate_group_members",
]
DAY_FIELDS = [
    "local_date",
    "primary_state",
    "evidence_conditions",
    "publication_conditions",
    "population",
]
RANGE_FIELDS = ["composition_version", "range_summary", "days", "population"]

# Markers: no failure, traceback, or repr of this unit's classes may show them.
MARKER_DATE = date(1987, 6, 5)
MARKER_FIGURES = (24382, 7314159, 1, 300, 3, 7)
MARKER_RECORD = 8_314_159_265
MARKER_INSTALLATION = "synthetic-installation-marker"
MARKER_DERIVATION = "derive-heart-rate-summary@7314159"
MARKER_TEXT = "synthetic-compose-private-marker"
MARKER_TEXTS = (
    MARKER_INSTALLATION,
    MARKER_TEXT,
    "1987-06-05",
    "1987, 6, 5",
    "7314159",
    "24382",
    "8314159265",
)


# ---- Bodies ----


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def body_of(count, total, minimum, maximum, groups=0, members=0) -> bytes:
    """derive-heart-rate-summary@1 R11's body, written by hand in canonical form: sorted keys, no whitespace."""
    return (
        f'{{"duplicate_group_members":{members},"duplicate_groups":{groups},'
        f'"maximum_beats_per_minute":{maximum},"minimum_beats_per_minute":{minimum},'
        f'"sample_count":{count},"sum_beats_per_minute":{total}}}'
    ).encode("ascii")


def attainable(figures) -> bool:
    """R6's figure rules, written out here, used to keep generated fixtures valid."""
    count, total, minimum, maximum, groups, members = figures
    if not all(type(value) is int and 0 <= value <= LIMIT for value in figures):
        return False
    if count < 1 or not (1 <= minimum <= 300 and 1 <= maximum <= 300):
        return False
    if count == 1:
        ok = minimum == maximum == total
    else:
        ok = (
            minimum <= maximum
            and minimum + maximum + (count - 2) * minimum
            <= total
            <= minimum + maximum + (count - 2) * maximum
        )
    return ok and groups <= count and (members == 0 if groups == 0 else members >= 2 * groups)


# ---- Synthetic daily summaries ----
#
# Every valid daily summary is written by the published derive unit, from synthetic records the published processor
# interprets: a plan of records realizes each fixture's state, evidence conditions, and figures (Ground rules). Only
# where a synthetic window cannot hold the figures, more than DERIVE_CAPACITY observations or totals near 2^53, does
# summary_contract.build_summary write a hand-written body. A processor or derivation version the derive unit never
# writes is set by hand on a derived summary, as R5's forged versions are.

DERIVE_CAPACITY = 30000
NO_VALUE_DERIVABLE = frozenset(
    {"equal-time-conflict", "selection-unresolved", "source-conflict", "unallocatable-interval"}
)
# The evidence conditions this file's record plans make the published derive unit report, by state.
DERIVABLE_CONDITIONS = {
    "measured": frozenset({"duplicate-grouped", "inferred-attribution"}),
    "partial": frozenset(
        {
            "duplicate-grouped",
            "equal-time-conflict",
            "inferred-attribution",
            "source-conflict",
            "unallocatable-interval",
        }
    ),
    "missing": frozenset(),
    "failed": NO_VALUE_DERIVABLE,
    "quarantined": NO_VALUE_DERIVABLE,
    "policy-pending": NO_VALUE_DERIVABLE,
    "unresolved": NO_VALUE_DERIVABLE,
}
# The processing fact of the record that gives a state without a value, and that record's standing.
STATE_RECORD = {
    "failed": ("failed", "failed"),
    "quarantined": ("quarantine", "quarantined"),
    "policy-pending": ("policy-pending", "policy-pending"),
    "unresolved": ("unmodeled", "unresolved"),
}
DEFAULT_FIGURES = (2, 150, 70, 80, 0, 0)
FALLBACK = 'fallback-timezone:[["policy-a"],"2025b"]'


@dataclasses.dataclass(frozen=True)
class DaySpec:
    """The facts of one synthetic daily Heart Rate summary, and the publication conditions the caller attaches."""

    local_date: date
    state: str = "measured"
    figures: tuple | None = None
    conditions: frozenset = frozenset()
    publication: tuple = ()
    processor: str = PROCESSOR_V1
    derivation: str = DERIVE_V1
    first_id: int = 1
    installation: str = "installation-synthetic-a"


def figures_of(spec: DaySpec):
    if spec.state not in VALUED_STATES:
        return None
    return DEFAULT_FIGURES if spec.figures is None else spec.figures


def observations_of(figures) -> int:
    """Samples a body counts plus the extra members its Duplicate Groups collapse."""
    return figures[0] + figures[5] - figures[4]


def beyond_a_window(spec: DaySpec) -> bool:
    """Whether the figures need more observations than a synthetic window holds: the one hand-written-body case."""
    figures = figures_of(spec)
    return figures is not None and max(figures[0], observations_of(figures)) > DERIVE_CAPACITY


def check_plannable(spec: DaySpec) -> None:
    conditions = spec.conditions
    ok = conditions <= DERIVABLE_CONDITIONS[spec.state]
    ok = ok and not (
        "selection-unresolved" in conditions
        and conditions & {"equal-time-conflict", "unallocatable-interval"}
    )
    figures = figures_of(spec)
    ok = ok and not ("duplicate-grouped" in conditions and figures is not None and figures[4] == 0)
    if not ok:
        raise AssertionError(f"no record plan gives {spec.state} with {sorted(conditions)}")


def plan_of(spec: DaySpec) -> list[tuple[str, int, str]]:
    """(role, record identity, standing) of each record the fixture gives the derive unit."""
    check_plannable(spec)
    first, conditions, plan = spec.first_id, spec.conditions, []
    if spec.state in VALUED_STATES:
        plan.append(("values", first, "contributing"))
        if "duplicate-grouped" in conditions:
            plan.append(("group", first + 1, "contributing"))
    if "equal-time-conflict" in conditions:
        plan += [("tie", first + 2, "unresolved"), ("tie", first + 3, "unresolved")]
    if "unallocatable-interval" in conditions:
        plan.append(("undated", first + 4, "unresolved"))
    if "selection-unresolved" in conditions:
        plan += [("origin-a", first + 5, "unresolved"), ("origin-b", first + 6, "unresolved")]
    if "source-conflict" in conditions:
        plan.append(("conflict", first + 7, "in-conflict"))
    if spec.state == "partial" and not conditions & {
        "equal-time-conflict",
        "unallocatable-interval",
        "source-conflict",
    }:
        plan.append(("quarantine", first + 8, "quarantined"))
    if spec.state in STATE_RECORD:
        plan.append(("state", first + 8, STATE_RECORD[spec.state][1]))
    return plan


def hand_standings(spec: DaySpec) -> list[str]:
    """The standings of a hand-written summary's manifest: two contributing records, and one unresolved if partial."""
    standings = ["contributing", "contributing"] + (
        ["unresolved"] if spec.state == "partial" else []
    )
    if "source-conflict" in spec.conditions:
        standings.append("in-conflict")
    return standings


def standings_of(spec: DaySpec) -> list[str]:
    return (
        hand_standings(spec)
        if beyond_a_window(spec)
        else [standing for _, _, standing in plan_of(spec)]
    )


def sample_values(figures) -> list[int]:
    """Values realizing the count, sum, minimum, and maximum: one sample at each extreme, the rest between."""
    count, total, minimum, maximum = figures[:4]
    if count == 1:
        return [minimum]
    values, extra = [minimum, maximum], total - minimum - maximum - (count - 2) * minimum
    for _ in range(count - 2):
        step = min(extra, maximum - minimum)
        values.append(minimum + step)
        extra -= step
    assert extra == 0, figures
    return values


def usable(record_id: int, outcome: Outcome, origin: str | None = None) -> RecordEvidence:
    return RecordEvidence(
        record_id, record_id + 500, HC, origin or ORIGIN_A, "projection", outcome, False, outcome
    )


def records_of(spec: DaySpec) -> list[RecordEvidence]:
    """The synthetic records of a fixture's plan, each revision interpreted by the published processor."""
    day, conditions, figures = spec.local_date, spec.conditions, figures_of(spec)
    group_copies = []
    records = []
    for role, record_id, _ in plan_of(spec):
        placement = revision(record_id, [(at(day, 12), 70)], ORIGIN_A)
        if role == "values":
            groups, members = figures[4], figures[5]
            copies = [2] * (groups - 1) + [members - 2 * (groups - 1)] if groups else []
            samples = []
            for index, value in enumerate(sample_values(figures)):
                instant = at(day, 0) + index * NS
                samples.append((instant, value))
                extra = [(instant, value)] * (copies[index] - 1) if index < groups else []
                if index == 0 and "duplicate-grouped" in conditions:
                    group_copies = extra
                else:
                    samples.extend(extra)
            outcome = revision(record_id, samples, ORIGIN_A)
            if "inferred-attribution" in conditions:
                outcome = dataclasses.replace(outcome, policy_identity=FALLBACK)
            records.append(usable(record_id, outcome))
        elif role == "group":
            records.append(usable(record_id, revision(record_id, group_copies, ORIGIN_A)))
        elif role == "tie":
            bpm = 61 if record_id == spec.first_id + 2 else 62
            records.append(
                usable(record_id, revision(record_id, [(at(day, 23, 50), bpm)], ORIGIN_A))
            )
        elif role == "undated":
            # Start D-1 12:00Z at +00:00, end D+1 01:00Z at +03:00: the sample at D 22:30Z falls on D under the
            # start offset and on D+1 under the end offset, so the record cannot be placed (derive R8).
            samples = [(at(day - DAY, 13), 65), (at(day, 10), 70), (at(day, 22, 30), 75)]
            records.append(
                usable(
                    record_id,
                    revision(
                        record_id,
                        samples,
                        ORIGIN_A,
                        start=at(day - DAY, 12),
                        end=at(day + DAY, 1),
                        end_offset="+03:00",
                    ),
                )
            )
        elif role in ("origin-a", "origin-b"):
            origin, minute = (ORIGIN_A, 0) if role == "origin-a" else (ORIGIN_B, 10)
            records.append(
                usable(record_id, revision(record_id, [(at(day, 23, minute), 66)], origin), origin)
            )
        elif role == "conflict":
            records.append(
                RecordEvidence(
                    record_id, record_id + 500, HC, ORIGIN_A, "conflict", None, False, placement
                )
            )
        else:
            fact = "quarantine" if role == "quarantine" else STATE_RECORD[spec.state][0]
            if fact == "failed":
                records.append(
                    RecordEvidence(
                        record_id,
                        record_id + 500,
                        HC,
                        ORIGIN_A,
                        "projection",
                        None,
                        True,
                        placement,
                    )
                )
            else:
                outcome = Outcome(8000 + record_id, fact, PROCESSOR_V1, "none", None, None, None)
                records.append(
                    RecordEvidence(
                        record_id,
                        record_id + 500,
                        HC,
                        ORIGIN_A,
                        "projection",
                        outcome,
                        False,
                        placement,
                    )
                )
    return records


def positions_of(spec: DaySpec) -> tuple:
    return (DeliveryPosition(spec.installation, 41, RECEIPT, RECEIPT + timedelta(seconds=3)),)


def hand_written_summary(spec: DaySpec) -> HealthSummary:
    """A summary whose body a synthetic window cannot hold, built with summary-contract@1 (Ground rules)."""
    entries = []
    for index, standing in enumerate(hand_standings(spec)):
        record_id = spec.first_id + index
        if standing == "in-conflict":
            entries.append(EvidenceEntry(record_id, record_id + 500, None, standing, None, None))
            continue
        policy = FALLBACK if "inferred-attribution" in spec.conditions and index == 0 else "none"
        entries.append(
            EvidenceEntry(
                record_id, record_id + 500, record_id + 9000, standing, spec.processor, policy
            )
        )
    reported = {name for name in spec.conditions if name not in COMPUTED}
    return build_summary(
        measure=HR_MEASURE,
        record_type=HR_RECORD_TYPE,
        local_date=spec.local_date,
        derivation_version=spec.derivation,
        processor_version=spec.processor,
        source_selection_policy=None,
        evidence=tuple(entries),
        reported_conditions=tuple(sorted(reported)),
        positions=positions_of(spec),
        body=body_of(*figures_of(spec)),
    )


@functools.cache
def build_day_summary(spec: DaySpec) -> HealthSummary:
    if beyond_a_window(spec):
        summary = hand_written_summary(spec)
    else:
        summary = derive_heart_rate_summary.derive_heart_rate_summary(
            local_date=spec.local_date,
            processor_version=PROCESSOR_V1,
            evidence=records_of(spec),
            policies=[],
            positions=positions_of(spec),
        )
        if spec.processor != PROCESSOR_V1 or spec.derivation != DERIVE_V1:
            summary = dataclasses.replace(
                summary,
                header=dataclasses.replace(
                    summary.header,
                    processor_version=spec.processor,
                    derivation_version=spec.derivation,
                ),
            )
    # The fixture checks itself against the published units before any test relies on it.
    header = summary.header
    counts = Coverage(*(standings_of(spec).count(standing) for standing in STANDING_NAMES))
    if (
        header.primary_state,
        set(header.evidence_conditions),
        figures_in(summary),
        header.coverage,
    ) != (spec.state, set(spec.conditions), figures_of(spec), counts):
        raise AssertionError(
            f"fixture gave {header.primary_state} {header.evidence_conditions} "
            f"{figures_in(summary)} {header.coverage}"
        )
    return summary


_SPEC_PUBLICATION = object()


def make_day(spec: DaySpec, publication: Any = _SPEC_PUBLICATION) -> RangeDay:
    return RangeDay(
        build_day_summary(spec),
        spec.publication if publication is _SPEC_PUBLICATION else publication,
    )


def forged(
    day: RangeDay,
    *,
    publication: Any = _SPEC_PUBLICATION,
    body=_SPEC_PUBLICATION,
    digest=_SPEC_PUBLICATION,
    **header_changes,
) -> RangeDay:
    """A copy of `day` with header fields, body bytes, or body digest replaced by hand."""
    summary = day.summary
    header = dataclasses.replace(summary.header, **header_changes)
    if digest is not _SPEC_PUBLICATION:
        header = dataclasses.replace(header, body_sha256=digest)
    summary = dataclasses.replace(summary, header=header)
    if body is not _SPEC_PUBLICATION:
        summary = dataclasses.replace(summary, body_bytes=body)
    return RangeDay(
        summary, day.publication_conditions if publication is _SPEC_PUBLICATION else publication
    )


def with_body(day: RangeDay, body) -> RangeDay:
    """`day` carrying `body`, with a header digest that matches it."""
    return forged(day, body=body, digest=None if body is None else sha(body))


def custom(first: date, last: date) -> RangePeriod:
    return RangePeriod("custom", first, last)


def week(first: date = date(2026, 11, 22)) -> list[date]:
    return [first + offset * DAY for offset in range(7)]


WEEK = custom(date(2026, 11, 22), TODAY)


def compose(period, days) -> HeartRateRange:
    return compose_heart_rate_range(period=period, days=days)


# ---- Independent model ----


def model_dates(first: date, last: date) -> tuple[date, ...]:
    return tuple(
        date.fromordinal(number) for number in range(first.toordinal(), last.toordinal() + 1)
    )


def coverage_counts(spec: DaySpec) -> dict[str, int]:
    standings = standings_of(spec)
    return {standing: standings.count(standing) for standing in STANDING_NAMES}


def expected_range_summary(period: RangePeriod, specs, publications) -> RangeSummary:
    """range-summary-contract@1 R10-R13 over the fixtures' own facts, for the Heart Rate measure."""
    dates = model_dates(period.first_date, period.last_date)
    given = {spec.local_date for spec in specs}
    totals = {
        standing: sum(coverage_counts(spec)[standing] for spec in specs)
        for standing in STANDING_NAMES
    }
    absent = tuple(day for day in dates if day not in given)
    distinct = [set(conditions) for conditions in publications]
    return RangeSummary(
        contract_version=RANGE_V1,
        measure=HR_MEASURE,
        record_type=HR_RECORD_TYPE,
        period=period,
        date_count=len(dates),
        valued_dates=tuple(
            sorted(spec.local_date for spec in specs if spec.state in VALUED_STATES)
        ),
        absent_dates=absent,
        primary_state_counts=tuple(
            (name, sum(1 for spec in specs if spec.state == name)) for name in STATE_NAMES
        ),
        evidence_condition_counts=tuple(
            (name, sum(1 for spec in specs if name in spec.conditions)) for name in EVIDENCE_NAMES
        ),
        publication_condition_counts=tuple(
            (name, sum(1 for names in distinct if name in names)) for name in PUBLICATION_NAMES
        ),
        coverage=Coverage(*(totals[standing] for standing in STANDING_NAMES)),
        processor_versions=tuple(sorted({spec.processor for spec in specs})),
        derivation_versions=tuple(sorted({spec.derivation for spec in specs})),
        complete=not absent
        and all(spec.state == "measured" for spec in specs)
        and not any(distinct),
    )


def populated(population: SamplePopulation | None) -> SamplePopulation:
    """A population the test expects to exist, typed as one; the comparison that follows checks it."""
    return cast(SamplePopulation, population)


def population_of(figures_list):
    """R8: exact sums of counts, sums, and group counts; smallest minimum; largest maximum; the exact mean."""
    figures_list = [figures for figures in figures_list if figures is not None]
    if not figures_list:
        return None
    count = sum(figures[0] for figures in figures_list)
    total = sum(figures[1] for figures in figures_list)
    return SamplePopulation(
        count,
        total,
        Fraction(total, count),
        min(figures[2] for figures in figures_list),
        max(figures[3] for figures in figures_list),
        sum(figures[4] for figures in figures_list),
        sum(figures[5] for figures in figures_list),
    )


def ordered_conditions(given) -> tuple[str, ...]:
    names = set(given)
    return tuple(name for name in PUBLICATION_NAMES if name in names)


def expected_entry(local_date, state, evidence, publication, figures) -> HeartRateDay:
    return HeartRateDay(
        local_date,
        state,
        tuple(sorted(evidence)),
        ordered_conditions(publication),
        population_of([figures]),
    )


def expected_range(period: RangePeriod, specs, publications=None) -> HeartRateRange:
    publications = (
        [spec.publication for spec in specs] if publications is None else list(publications)
    )
    entries = tuple(
        expected_entry(spec.local_date, spec.state, spec.conditions, given, figures_of(spec))
        for spec, given in zip(specs, publications, strict=True)
    )
    return HeartRateRange(
        V1,
        expected_range_summary(period, specs, publications),
        entries,
        population_of([figures_of(spec) for spec in specs]),
    )


def random_figures(rng: random.Random, big: bool = False) -> tuple:
    if big:
        count = rng.randint(2**44, 2**44 + 2**43)
        minimum, maximum = rng.randint(280, 300), 300
    else:
        count = rng.choice((1, 1, 2, 3, 5, rng.randint(6, 40)))
        minimum = rng.randint(1, 300)
        maximum = rng.randint(minimum, 300)
    if count == 1:
        maximum = total = minimum
    else:
        total = rng.randint(
            minimum + maximum + (count - 2) * minimum, minimum + maximum + (count - 2) * maximum
        )
    groups = rng.choice((0, 0, 1, rng.randint(0, count)))
    members = 0 if groups == 0 else rng.randint(2 * groups, 2 * groups + rng.choice((0, 1, 12)))
    figures = (count, total, minimum, maximum, groups, members)
    assert attainable(figures), figures
    return figures


def random_specs(
    rng: random.Random, dates, density: float = 0.7, big: float = 0.0
) -> list[DaySpec]:
    specs = []
    for index, day in enumerate(dates):
        if rng.random() > density:
            continue
        state = rng.choice(STATE_NAMES)
        figures = random_figures(rng, rng.random() < big) if state in VALUED_STATES else None
        conditions = {name for name in sorted(DERIVABLE_CONDITIONS[state]) if rng.random() < 0.3}
        if figures is not None and figures[4] == 0:
            conditions.discard("duplicate-grouped")
        if "selection-unresolved" in conditions:
            conditions -= {"equal-time-conflict", "unallocatable-interval"}
        specs.append(
            DaySpec(
                day,
                state,
                figures,
                frozenset(conditions),
                tuple(rng.sample(PUBLICATION_NAMES, rng.choice((0, 0, 0, 1, 2, 3)))),
                processor=rng.choice((PROCESSOR_V1, PROCESSOR_V1, "interpret-heart-rate@2")),
                first_id=1 + 10 * index,
            )
        )
    return specs


# ---- Daily summaries through the published derive unit ----

BASE_PROJECTION = HEART_RATE_VECTORS["heart-rate-maximal"]["projection"]
ORIGIN_A = "org.synthetic.watch"
ORIGIN_B = "org.synthetic.phone"
HC = "health-connect"
EPOCH = datetime(1970, 1, 1)
NS = 10**9


def at(day: date, hour: int, minute: int = 0) -> int:
    """The UTC instant `day` at the given time, in nanoseconds since the Unix epoch."""
    return (
        (datetime(day.year, day.month, day.day) - EPOCH) // timedelta(seconds=1)
        + hour * 3600
        + minute * 60
    ) * NS


def text_of(instant: int) -> str:
    moment = EPOCH + timedelta(seconds=instant // NS)
    return (
        f"{moment.year:04d}-{moment.month:02d}-{moment.day:02d}T{moment.hour:02d}:{moment.minute:02d}:"
        f"{moment.second:02d}Z"
    )


def revision(
    record_id: int,
    samples,
    origin: str,
    start: int | None = None,
    end: int | None = None,
    end_offset: str = "+00:00",
) -> Outcome:
    """The published processor's Canonical Revision of one series of (instant, bpm) samples. The interval defaults to
    the first and last instants; the start offset is +00:00."""
    instants = [instant for instant, _ in samples]
    built = copy.deepcopy(BASE_PROJECTION)
    built["metadata"]["id"] = f"00000000-0000-4000-8000-{record_id:012d}"
    built["metadata"]["data_origin"] = {"package_name": origin}
    built["record"] = {
        "start_time": text_of(min(instants) if start is None else start),
        "end_time": text_of(max(instants) if end is None else end),
        "start_zone_offset": "+00:00",
        "end_zone_offset": end_offset,
        "samples": [
            {"time": text_of(instant), "beats_per_minute": bpm} for instant, bpm in samples
        ],
    }
    data = json.dumps(built, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    given = ProcessingInput(
        source_system_kind=HC,
        origin=origin,
        record_type="heart-rate",
        source_identity=built["metadata"]["id"],
        record_id=record_id,
        selection_id=record_id + 500,
        evidence_id=record_id + 900,
        projection_sha256=sha(data),
        last_modified_time=datetime(2026, 1, 15, 9, tzinfo=UTC),
        projection_schema_version=1,
        projection=data,
    )
    result = interpret(given, PROCESSOR, [])  # ty: ignore[invalid-argument-type]  # Frozen processor attributes satisfy the protocol read-only use at runtime.
    assert type(result) is CanonicalRevision, result
    endpoints = result.header.time
    return Outcome(
        7000 + record_id,
        "revision",
        result.processor_version,
        result.policy_identity,
        endpoints.start.local_date,
        cast(Any, endpoints.end).local_date,
        result.body_bytes,
    )


@functools.cache
def derived_summary(day: date, window: str) -> HealthSummary:
    """The published derive unit's summary of one named window on `day`."""
    series, policy_origins = DERIVED_WINDOWS[window][0], DERIVED_WINDOWS[window][1]
    evidence = []
    for record_id, origin, samples in series:
        outcome = revision(
            record_id, [(at(day, hour, minute), bpm) for hour, minute, bpm in samples], origin
        )
        evidence.append(
            RecordEvidence(
                record_id, record_id + 500, HC, origin, "projection", outcome, False, outcome
            )
        )
    policies = (
        [
            SelectionPolicy(
                31, tuple((HC, origin) for origin in policy_origins), day - 2 * DAY, day + 2 * DAY
            )
        ]
        if policy_origins
        else []
    )
    return derive_heart_rate_summary.derive_heart_rate_summary(
        local_date=day,
        processor_version=PROCESSOR_V1,
        evidence=evidence,
        policies=policies,
        positions=POSITIONS,
    )


def hm(*samples):
    """(hour, minute, bpm) triples from (hour, bpm) or (hour, minute, bpm)."""
    return tuple((item[0], 0, item[1]) if len(item) == 2 else tuple(item) for item in samples)


# name: (series as (record id, origin, samples), policy origins, state, evidence conditions, figures)
DERIVED_WINDOWS = {
    "one": (((1, ORIGIN_A, hm((8, 72))),), (), "measured", (), (1, 72, 72, 72, 0, 0)),
    "many": (
        ((1, ORIGIN_A, hm(*[(hour, 55 + 3 * hour) for hour in range(24)])),),
        (),
        "measured",
        (),
        (24, 2148, 55, 124, 0, 0),
    ),
    "group": (
        ((1, ORIGIN_A, hm((8, 72), (9, 80))), (2, ORIGIN_A, hm((8, 72), (10, 90)))),
        (),
        "measured",
        ("duplicate-grouped",),
        (3, 242, 72, 90, 1, 2),
    ),
    "inside": (
        ((4, ORIGIN_A, hm((8, 72), (8, 72), (9, 75))),),
        (),
        "measured",
        (),
        (2, 147, 72, 75, 1, 2),
    ),
    "three-way": (
        (
            (1, ORIGIN_A, hm((8, 72), (9, 80))),
            (2, ORIGIN_A, hm((8, 72), (10, 90))),
            (3, ORIGIN_A, hm((8, 72))),
        ),
        (),
        "measured",
        ("duplicate-grouped",),
        (3, 242, 72, 90, 1, 3),
    ),
    "tie": (
        (
            (1, ORIGIN_A, hm((8, 72), (9, 80))),
            (2, ORIGIN_A, hm((8, 73))),
            (3, ORIGIN_A, hm((11, 64))),
        ),
        (),
        "partial",
        ("equal-time-conflict",),
        (1, 64, 64, 64, 0, 0),
    ),
    "extremes": (
        ((1, ORIGIN_A, hm((1, 1), (2, 300), (3, 72))),),
        (),
        "measured",
        (),
        (3, 373, 1, 300, 0, 0),
    ),
    "low": (((1, ORIGIN_A, hm((6, 1))),), (), "measured", (), (1, 1, 1, 1, 0, 0)),
    "high": (((1, ORIGIN_A, hm((6, 300))),), (), "measured", (), (1, 300, 300, 300, 0, 0)),
    "policy-excludes": (
        ((1, ORIGIN_A, hm((8, 72), (9, 74))), (2, ORIGIN_B, hm((9, 75)))),
        (ORIGIN_A,),
        "measured",
        (),
        (2, 146, 72, 74, 0, 0),
    ),
    "tie-only": (
        ((1, ORIGIN_A, hm((8, 72))), (2, ORIGIN_A, hm((8, 73)))),
        (),
        "unresolved",
        ("equal-time-conflict",),
        None,
    ),
    "two-origins": (
        ((1, ORIGIN_A, hm((8, 72))), (2, ORIGIN_B, hm((9, 75)))),
        (),
        "unresolved",
        ("selection-unresolved",),
        None,
    ),
    "empty": ((), (), "missing", (), None),
}


def derived_day(day: date, window: str, publication=()) -> RangeDay:
    return RangeDay(derived_summary(day, window), publication)


def figures_in(summary: HealthSummary):
    """The six figures of a summary's body, read by this file with the standard JSON parser."""
    if summary.body_bytes is None:
        return None
    body = json.loads(summary.body_bytes)
    return (
        body["sample_count"],
        body["sum_beats_per_minute"],
        body["minimum_beats_per_minute"],
        body["maximum_beats_per_minute"],
        body["duplicate_groups"],
        body["duplicate_group_members"],
    )


# ---- Stand-ins for summarize_range and for the unit's own value classes (R11) ----


@contextlib.contextmanager
def summarize_stand_in(behaviour):
    """Replace `range_summary_contract.summarize_range` for one block. `behaviour(original, args, kwargs)` gives the
    stand-in's result or raises. The yielded list records the keyword names of each call."""
    original = range_summary_contract.summarize_range
    calls = []

    def stand_in(*args, **kwargs):
        calls.append(tuple(sorted(kwargs)) + (len(args),))
        return behaviour(original, args, kwargs)

    range_summary_contract.summarize_range = stand_in
    try:
        yield calls
    finally:
        range_summary_contract.summarize_range = original


class _Raising:
    """A stand-in behaviour that raises an exception built beforehand, or what a factory returns. `raised` records each
    object it raised, so a test can check it raised exactly the prepared one."""

    def __init__(self, raised) -> None:
        self.factory = raised if not isinstance(raised, BaseException) else (lambda: raised)
        self.prepared = raised if isinstance(raised, BaseException) else None
        self.raised: list[BaseException] = []

    def __call__(self, original, args, kwargs):
        value = self.factory()
        self.raised.append(value)
        raise value


def raising(raised) -> _Raising:
    return _Raising(raised)


def returning(convert):
    def behaviour(original, args, kwargs):
        return convert(original(*args, **kwargs))

    return behaviour


class ForgedRangeSummary(RangeSummary):
    """A subclass of the shared result, which a correct summarize_range never returns."""


def as_subclass(result: RangeSummary) -> RangeSummary:
    return ForgedRangeSummary(
        **{item.name: getattr(result, item.name) for item in dataclasses.fields(result)}
    )


@contextlib.contextmanager
def digest_raising(factory):
    """Replace `hashlib.sha256` for one block. Only a call made directly from the unit's own module raises; every
    other caller, a dependency included, gets the genuine digest. The yielded list records each injected fault."""
    original = hashlib.sha256
    calls = []

    def stand_in(*args, **kwargs):
        if sys._getframe(1).f_globals.get("__name__") != unit.__name__:
            return original(*args, **kwargs)
        calls.append("sha256")
        raise factory()

    hashlib.sha256 = stand_in  # ty: ignore[invalid-assignment] - the probe replaces the digest on purpose
    try:
        yield calls
    finally:
        hashlib.sha256 = original


@contextlib.contextmanager
def construction_raising(cls: type, factory):
    """Make constructing the unit's own value class `cls` raise, for one block, keeping the class object itself: the
    name, its identity, and exact-type checks against it are unchanged, and a constructor bound at import is reached
    too. The yielded list records each injected fault."""
    had_own = "__init__" in vars(cls)
    original = cast(Any, vars(cls).get("__init__"))
    calls = []

    def raising_init(self, *args, **kwargs):
        # Only a construction made directly from the unit's own module is faulted; any other caller gets the class's
        # ordinary initializer.
        if sys._getframe(1).f_globals.get("__name__") != unit.__name__:
            if had_own:
                return original(self, *args, **kwargs)
            return super(cls, self).__init__(*args, **kwargs)  # ty: ignore[invalid-super-argument] - any class
        calls.append(cls.__name__)
        raise factory()

    cls.__init__ = raising_init  # ty: ignore[invalid-assignment] - the probe replaces the initializer on purpose
    try:
        yield calls
    finally:
        if had_own:
            cls.__init__ = original
        else:
            del cls.__init__


# ---- The unit's own source (R6) ----
#
# R6: the reader never uses summary-contract@1's private helpers. The suite checks the unit's own source statically and
# never names, replaces, or depends on any private function of a dependency or on how its public functions work.

PACKAGE = "activity_tracker_portal"
PACKAGE_SOURCE = ROOT / "src" / PACKAGE
UNIT_MODULE = f"{PACKAGE}.compose_heart_rate_range"
UNIT_SOURCE = PACKAGE_SOURCE / "compose_heart_rate_range.py"


def is_private(name: str) -> bool:
    """A `_`-prefixed name that is not a dunder such as `__name__`."""
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def package_module(dotted: str) -> bool:
    parts = dotted.split(".")
    if parts[0] != PACKAGE:
        return False
    rest = parts[1:]
    return (
        not rest
        or PACKAGE_SOURCE.joinpath(*rest).with_suffix(".py").is_file()
        or PACKAGE_SOURCE.joinpath(*rest, "__init__.py").is_file()
    )


OTHER = ("other",)
IMPORT_MODULE = ("import_module",)
BUILTIN_NAMES = frozenset({"getattr", "hasattr", "setattr", "delattr", "vars", "__import__"})
CERTAIN_KINDS = ("module", "import_module", "builtin")
# The package modules the Interface lets the unit import, besides its own module and the package itself.
DECLARED_DEPENDENCIES = frozenset(
    {
        f"{PACKAGE}.range_summary_contract",
        f"{PACKAGE}.summary_contract",
        f"{PACKAGE}.derive_heart_rate_summary",
    }
)


def _target_names(target) -> list[str]:
    """The names an assignment, augmented assignment, for, with, or del target binds: exactly the Name nodes reached
    through Tuple, List, and Starred. An Attribute or Subscript target binds nothing."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        return [name for item in target.elts for name in _target_names(item)]
    if isinstance(target, ast.Starred):
        return _target_names(target.value)
    return []


def _type_parameter_names(node) -> list[str]:
    """PEP 695 type parameters of a def, class, or type statement: TypeVar, ParamSpec, and TypeVarTuple names."""
    return [parameter.name for parameter in getattr(node, "type_params", ()) or ()]


def _bindings(tree) -> dict[str, list]:
    """Every binding of every name anywhere in the file, in any scope, as Python 3.14 makes them: a module, importer,
    or builtin meaning, an alias expression to resolve, or OTHER for a binding to anything else."""
    found: dict[str, list] = collections.defaultdict(list)

    def other(*names: str) -> None:
        for name in names:
            found[name].append(OTHER)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                bound = alias.asname or parts[0]
                if alias.asname is None:
                    certain_root = parts[0] in (PACKAGE, "importlib", "builtins")
                    meaning = ("module", parts[0]) if certain_root else OTHER
                elif parts[0] in ("importlib", "builtins") and len(parts) == 1:
                    meaning = ("module", parts[0])
                else:
                    meaning = ("module", alias.name) if package_module(alias.name) else OTHER
                found[bound].append(meaning)
        elif isinstance(node, ast.ImportFrom):
            base = _relative_base(node.module, node.level)
            for alias in node.names:
                if alias.name == "*":
                    continue
                bound = alias.asname or alias.name
                if base == "importlib" and alias.name == "import_module":
                    found[bound].append(IMPORT_MODULE)
                elif base == "builtins" and alias.name in BUILTIN_NAMES:
                    found[bound].append(("builtin", alias.name))
                elif base is not None and package_module(f"{base}.{alias.name}"):
                    found[bound].append(("module", f"{base}.{alias.name}"))
                else:
                    other(bound)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found[target.id].append(("alias", node.value))
                else:
                    other(*_target_names(target))
        elif isinstance(node, ast.AnnAssign):
            # An annotation without a value binds nothing.
            if isinstance(node.target, ast.Name) and node.value is not None:
                found[node.target.id].append(("alias", node.value))
        elif isinstance(node, (ast.AugAssign, ast.For, ast.AsyncFor, ast.comprehension)):
            other(*_target_names(node.target))
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            other(*_target_names(node.optional_vars))
        elif isinstance(node, ast.Delete):
            for target in node.targets:
                other(*_target_names(target))
        elif isinstance(node, ast.ExceptHandler) and node.name:
            other(node.name)
        elif isinstance(node, ast.NamedExpr):
            other(node.target.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            other(node.name, *_type_parameter_names(node))
        elif isinstance(node, ast.TypeAlias):
            other(*_target_names(node.name), *_type_parameter_names(node))
        elif isinstance(node, ast.arg):
            other(node.arg)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            other(*node.names)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            other(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            other(node.rest)
    return found


def _relative_base(module, level: int):
    """The absolute module a static import names. A relative import always resolves against the package."""
    if not level:
        return module or ""
    parts = PACKAGE.split(".")
    if level - 1 >= len(parts):
        return None
    return ".".join(parts[: len(parts) - (level - 1)] + ([module] if module else []))


def _text(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _argument(call, index: int, keyword: str):
    """The node a call without unpacking passes for a parameter, by keyword or by position; None when absent."""
    for item in call.keywords:
        if item.arg == keyword:
            return item.value
    return call.args[index] if len(call.args) > index else None


def _literal_fromlist(node):
    """A literal fromlist: absent, None, or a tuple, list, or set display of str constants. Anything else is None,
    which defers the call."""
    if node is None or (isinstance(node, ast.Constant) and node.value is None):
        return ()
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)) and all(
        _text(item) is not None for item in node.elts
    ):
        return tuple(cast(ast.Constant, item).value for item in node.elts)
    return None


def _literal_package_anchor(node):
    """The __package__ of a literal globals dictionary display: str constant keys and literal values, no unpacking."""
    if not isinstance(node, ast.Dict) or any(key is None for key in node.keys):
        return None
    if not all(isinstance(item, ast.Constant) for item in (*node.keys, *node.values)):
        return None
    for key, value in zip(node.keys, node.values, strict=True):
        if _text(key) == "__package__":
            return _text(value)
    return None


class _Certainty:
    """What a name certainly denotes: a module, an importer, or a builtin only when every binding of it in the file
    binds that same thing."""

    def __init__(self, tree):
        self.bindings = _bindings(tree)
        self.cache: dict[str, object] = {}

    def resolved(self, binding, name: str, seen: frozenset):
        return self.expression(binding[1], seen | {name}) if binding[0] == "alias" else binding

    def name(self, name: str, seen: frozenset = frozenset()):
        if name in self.cache:
            return self.cache[name]
        if name not in self.bindings:
            return ("builtin", name) if name in BUILTIN_NAMES else OTHER
        if name in seen:
            return OTHER
        meanings = {self.resolved(binding, name, seen) for binding in self.bindings[name]}
        meaning = meanings.pop() if len(meanings) == 1 else OTHER
        if meaning[0] not in CERTAIN_KINDS:
            meaning = OTHER
        if not seen:
            self.cache[name] = meaning
        return meaning

    def uncertain(self) -> list[str]:
        """Names bound to a module, importer, or builtin somewhere and to something else elsewhere, about which the
        check says nothing."""
        out = []
        for name, bindings in self.bindings.items():
            meanings = {self.resolved(binding, name, frozenset()) for binding in bindings}
            if (
                any(meaning[0] in CERTAIN_KINDS for meaning in meanings)
                and self.name(name) == OTHER
            ):
                out.append(name)
        return sorted(out)

    def expression(self, node, seen: frozenset = frozenset()):
        if isinstance(node, ast.Name):
            return self.name(node.id, seen)
        if isinstance(node, ast.Attribute):
            base = self.expression(node.value, seen)
            if base == ("module", "importlib") and node.attr == "import_module":
                return IMPORT_MODULE
            if base == ("module", "builtins") and node.attr in BUILTIN_NAMES:
                return ("builtin", node.attr)
            if base[0] == "module" and package_module(f"{base[1]}.{node.attr}"):
                return ("module", f"{base[1]}.{node.attr}")
            return OTHER
        if isinstance(node, ast.Call):
            imported = self.imported(node, seen)
            if imported is not None and imported[2] is not None and package_module(imported[2]):
                return ("module", imported[2])
        return OTHER

    def imported(self, call, seen: frozenset = frozenset()):
        """For an import_module or __import__ call through a certain alias whose relevant arguments are all literal:
        (module imported, fromlist entries, module the call returns for a binding, which only an absolute literal
        name gives). None for any other call, or any unpacked, computed, or otherwise non-literal shape."""
        function = self.expression(call.func, seen)
        if function not in (IMPORT_MODULE, ("builtin", "__import__")):
            return None
        if any(isinstance(item, ast.Starred) for item in call.args) or any(
            item.arg is None for item in call.keywords
        ):
            return None
        name = _text(_argument(call, 0, "name"))
        if name is None:
            return None
        if function == IMPORT_MODULE:
            if not name.startswith("."):
                return (name, (), name)
            package = _text(_argument(call, 1, "package"))
            if package is None:
                return None
            stripped, level = name.lstrip("."), len(name) - len(name.lstrip("."))
            parts = package.split(".")
            if level - 1 >= len(parts):
                return None
            return (
                ".".join(parts[: len(parts) - (level - 1)] + ([stripped] if stripped else [])),
                (),
                None,
            )
        fromlist = _literal_fromlist(_argument(call, 3, "fromlist"))
        level_node = _argument(call, 4, "level")
        if fromlist is None or (
            level_node is not None
            and not (isinstance(level_node, ast.Constant) and type(level_node.value) is int)
        ):
            return None
        level = 0 if level_node is None else cast(int, cast(ast.Constant, level_node).value)
        if level:
            anchor = _literal_package_anchor(_argument(call, 1, "globals"))
            if anchor is None:
                return None
            parts = anchor.split(".")
            if level - 1 >= len(parts):
                return None
            return (
                ".".join(parts[: len(parts) - (level - 1)] + ([name] if name else [])),
                fromlist,
                None,
            )
        return (name, fromlist, name if fromlist else name.split(".")[0])


def _analysis(source: str, own: str = UNIT_MODULE):
    tree = ast.parse(source)
    certain = _Certainty(tree)
    found: list[str] = []

    def in_package(dotted: str) -> bool:
        return dotted.split(".")[0] == PACKAGE

    def check_module(dotted: str) -> None:
        """A project module the unit imports: never a private one, and only a declared dependency, its own module, or
        the package itself."""
        if not in_package(dotted) or dotted in (own, PACKAGE):
            return
        if any(is_private(part) for part in dotted.split(".")):
            found.append(f"import of private {dotted!r}")
        elif dotted not in DECLARED_DEPENDENCIES:
            found.append(f"import of undeclared {dotted!r}")

    def check_entry(base: str, entry: str) -> None:
        """A name imported from a project module: a module of the package, or a name that must not be private."""
        if entry == "*" or base == own:
            return
        if package_module(f"{base}.{entry}"):
            check_module(f"{base}.{entry}")
        elif is_private(entry):
            found.append(f"import of private {entry!r} from {base!r}")

    def dependency(node):
        meaning = certain.expression(node)
        if meaning[0] == "module" and in_package(meaning[1]) and meaning[1] != own:
            return meaning[1]
        return None

    def builtin(node, name: str) -> bool:
        return certain.expression(node) == ("builtin", name)

    def namespace_module(node):
        # vars(M) or M.__dict__
        if isinstance(node, ast.Call) and builtin(node.func, "vars") and node.args:
            return dependency(node.args[0])
        if isinstance(node, ast.Attribute) and node.attr == "__dict__":
            return dependency(node.value)
        return None

    def private_text(node) -> bool:
        text = _text(node)
        return text is not None and is_private(text)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                check_module(alias.name)
        elif isinstance(node, ast.ImportFrom):
            base = _relative_base(node.module, node.level)
            if base is None or not in_package(base) or base == own:
                continue
            check_module(base)
            for alias in node.names:
                check_entry(base, alias.name)
        elif isinstance(node, ast.Attribute) and is_private(node.attr):
            module = dependency(node.value)
            if module:
                found.append(f"{module}.{node.attr}")
        elif (
            isinstance(node, ast.Subscript)
            and private_text(node.slice)
            and namespace_module(node.value)
        ):
            found.append(
                f"{namespace_module(node.value)} namespace [{cast(ast.Constant, node.slice).value!r}]"
            )
        elif isinstance(node, ast.Call):
            function = node.func
            for accessor in ("getattr", "hasattr", "setattr", "delattr"):
                if (
                    builtin(function, accessor)
                    and len(node.args) >= 2
                    and private_text(node.args[1])
                    and dependency(node.args[0])
                ):
                    found.append(
                        f"{accessor}({dependency(node.args[0])}, {cast(ast.Constant, node.args[1]).value!r})"
                    )
            if (
                isinstance(function, ast.Attribute)
                and function.attr == "get"
                and node.args
                and private_text(node.args[0])
                and namespace_module(function.value)
            ):
                found.append(
                    f"{namespace_module(function.value)} namespace get {cast(ast.Constant, node.args[0]).value!r}"
                )
            imported = certain.imported(node)
            if imported is not None and in_package(imported[0]):
                module, fromlist, _ = imported
                check_module(module)
                for entry in fromlist:
                    check_entry(module, entry)
    return found, certain.uncertain()


def private_package_accesses(source: str, own: str = UNIT_MODULE) -> list[str]:
    """Each place `source` certainly reaches a private name, or an undeclared module, of the package (R6).

    The check needs no model of scope or control flow. A name certainly denotes a dependency module, an importer, or a
    builtin only when every binding of it anywhere in the file binds that same thing: an import of it (including
    `from builtins import getattr`), a simple assignment of a name, a fully qualified chain, or a `builtins.` attribute
    that certainly denotes it, or an assignment of a literal absolute `import_module` or `__import__` call. A builtin
    the file never binds is certain. Any other binding of the name anywhere makes it uncertain, and the check says
    nothing about it. Bindings are collected exactly as Python makes them: assignment and `del` targets bind only the
    names reached through tuples, lists, and starred targets.

    The check refuses: a `_`-prefixed attribute on a certain dependency module, or fully qualified; `getattr`,
    `hasattr`, `setattr`, or `delattr`, through a certain alias, with a literal `_`-prefixed name on one;
    `vars(...)[...]`, `vars(...).get`, `__dict__[...]`, or `__dict__.get` with a literal `_`-prefixed key on one; and any
    import, static or a literal `import_module` or `__import__` call through a certain alias, of a private project
    module, of a private name from a project module, or of a project module other than a declared dependency, the
    unit's own module, or the package itself. A literal `fromlist` entry that names a module of the package is an
    import of that module. A call is resolved only when its relevant arguments are fully literal displays and it unpacks
    nothing; a relative name resolves against its literal package anchor, or for `__import__` against a literal
    `globals` dictionary's `__package__`.

    Everything else is left to implementation review (Residuals): uncertain names, non-literal or unpacked arguments
    and anchors, star imports, and `exec` or `eval`; and names computed at run time or reached through `sys.modules`."""
    return _analysis(source, own)[0]


def uncertain_package_names(source: str, own: str = UNIT_MODULE) -> list[str]:
    """Names bound to a module, importer, or builtin somewhere and to something else elsewhere in the file: left to
    implementation review."""
    return _analysis(source, own)[1]


# Sources the checker must refuse, and sources it must allow, so a gap in it cannot pass silently. The allowed ones
# include every false rejection, and the refused ones every missed violation, Astra found at Gate B round 2.
PRIVATE_ACCESS_SOURCES = (
    "from .summary_contract import _encode",
    "from activity_tracker_portal.summary_contract import _load_object as load",
    "from . import _interpret_projection_json",
    "from ._interpret_projection_json import check_strings",
    "import activity_tracker_portal._interpret_projection_json",
    "import activity_tracker_portal._interpret_projection_json as json_rules",
    "from . import summary_contract\nsummary_contract._encode({})",
    "from . import summary_contract as contract\nreader = contract._canonical",
    "import activity_tracker_portal.summary_contract\nactivity_tracker_portal.summary_contract._digest(b'')",
    "import activity_tracker_portal as package\npackage.summary_contract._encode",
    "from activity_tracker_portal import summary_contract as contract\ngetattr(contract, '_encode')",
    "from . import summary_contract\nhasattr(summary_contract, '_load_object')",
    "from . import summary_contract\nvars(summary_contract)['_encode']",
    "from . import summary_contract\nsummary_contract.__dict__['_encode']",
    "from . import summary_contract\nvars(summary_contract).get('_encode')",
    "from . import summary_contract\nsummary_contract.__dict__.get('_load_object')",
    "import importlib\nimportlib.import_module('activity_tracker_portal._interpret_projection_json')",
    "import importlib\nimportlib.import_module('._interpret_projection_json', 'activity_tracker_portal')",
    "import importlib as il\nil.import_module('activity_tracker_portal._interpret_projection_json')",
    "from importlib import import_module as _load_module\n"
    "def read():\n    return _load_module('activity_tracker_portal._interpret_projection_json')",
    "__import__('activity_tracker_portal._interpret_projection_json')",
    "from . import range_summary_contract\nrange_summary_contract._failure_boundary",
    "from .derive_heart_rate_summary import _Refusal",
    "from . import derive_heart_rate_summary as derive\nderive._samples",
    # Plain assignment aliases (Astra round 2, Heart Rate and Steps).
    "from . import summary_contract\n_SC = summary_contract\ndef read(body):\n    return _SC._encode(body)",
    "from . import summary_contract\ndef read(body):\n    sc = summary_contract\n    return sc._load_object(body)",
    "import activity_tracker_portal.summary_contract\nsc = activity_tracker_portal.summary_contract\nsc._encode",
    "from . import summary_contract as first\nsecond = first\nthird = second\nthird._digest(b'')",
    "from . import summary_contract\nclass Reader:\n    contract = summary_contract\n    found = contract._encode",
    "from . import summary_contract\ndef outer():\n    def inner():\n        return summary_contract._encode\n    return inner",
    # Literal dynamic imports, by keyword, through the built-in importer, and as assignments (Gate B round 3: Heart
    # Rate M01 and M02, Weight X12 and X18, Steps literal-private-keyword).
    "from importlib import import_module\ndef read():\n"
    "    import_module(name='activity_tracker_portal._interpret_projection_json')",
    "import importlib\nimportlib.import_module(name='activity_tracker_portal._interpret_projection_json')",
    "from builtins import __import__ as _load\ndef read():\n    _load('activity_tracker_portal._interpret_projection_json')",
    "import builtins\nbuiltins.__import__('activity_tracker_portal._interpret_projection_json')",
    "import importlib\nimportlib.import_module(package='activity_tracker_portal', name='._interpret_projection_json')",
    "from importlib import import_module as _load_module\n"
    "_private = _load_module(name='activity_tracker_portal._interpret_projection_json')",
    "from importlib import import_module as _load_module\n_shared = _load_module(name='activity_tracker_portal.summary_contract')\n"
    "_lookup = _shared._encode",
    "_shared = __import__('activity_tracker_portal.summary_contract', fromlist=['build_summary'])\n_shared._encode",
    "_package = __import__('activity_tracker_portal.summary_contract')\n_package.summary_contract._encode",
    # A class body after its own import of the dependency; global and nonlocal writes in the function that uses them
    # (Gate B round 3: Sleep).
    "class _Tools:\n    from . import summary_contract as reader\n    found = reader._encode",
    # Gate B round 4: a literal private entry in the built-in importer's fromlist (Heart Rate D06), a literal module
    # assignment (D17), the attribute setters, and a relative __import__ anchored by a literal globals dictionary.
    "def read():\n    __import__('activity_tracker_portal', fromlist=('_interpret_projection_json',))",
    "_shared = __import__('activity_tracker_portal.summary_contract', fromlist=['_encode'])",
    "def read(data):\n    from importlib import import_module\n"
    "    shared = import_module(name='activity_tracker_portal.summary_contract')\n    return shared._digest(data)",
    "from . import summary_contract\nsetattr(summary_contract, '_encode', None)",
    "from . import summary_contract\ndelattr(summary_contract, '_encode')",
    "__import__('_interpret_projection_json', {'__package__': 'activity_tracker_portal'}, None, (), 1)",
    # Gate B round 5: certain builtin aliases (Heart Rate P02, P03), the builtins module's accessors, and imports of
    # project modules the Interface does not declare, statically or through a literal fromlist (Weight V01).
    "load_module = __import__\ndef read(body):\n"
    "    return load_module('activity_tracker_portal.summary_contract', fromlist=('_digest',))._digest(body)",
    "from builtins import getattr\nfrom . import summary_contract\ndef read(body):\n"
    "    return getattr(summary_contract, '_digest')(body)",
    "import builtins\nfrom . import summary_contract\nbuiltins.getattr(summary_contract, '_digest')",
    "import builtins as b\nb.__import__('activity_tracker_portal._interpret_projection_json')",
    "from . import summary_contract\nlook = getattr\nlook(summary_contract, '_encode')",
    "from . import summary_contract\nnamespace = vars\nnamespace(summary_contract)['_encode']",
    "__import__('activity_tracker_portal', fromlist={'_interpret_projection_json'})",
    "__import__('activity_tracker_portal', fromlist=('interpret_steps',))",
    "from . import interpret_heart_rate",
    "import activity_tracker_portal.interpret_heart_rate",
    "from .interpret_heart_rate import BPM_MAX",
    "import importlib\nimportlib.import_module('activity_tracker_portal.operational_store')",
)
PUBLIC_ACCESS_SOURCES = (
    "from . import summary_contract\nsummary_contract.build_summary",
    "from . import range_summary_contract, summary_contract\nrange_summary_contract.summarize_range",
    "from .derive_heart_rate_summary import DERIVATION_VERSION, MEASURE, RECORD_TYPE",
    "class _Own(Exception):\n    pass\n_Own()\n_LIMIT = 2**53 - 1",
    "import json\njson._default_decoder",
    "from . import summary_contract\nsummary_contract.__name__\nsummary_contract.HealthSummary.__name__",
    "from .summary_contract import HealthSummary\nHealthSummary._fields_of_its_own",
    "import activity_tracker_portal.compose_heart_rate_range as own\nown._Refusal",
    # False rejections Astra found at Gate B round 2, in all four packs.
    "class _Grouping:\n    @staticmethod\n    def _dates(result):\n        return set(result.valued_dates)\n"
    "def _valued(result):\n    reader = _Grouping()\n    return reader._dates(result)\n"
    "def _publication_names():\n    from . import summary_contract as reader\n    return reader.PUBLICATION_CONDITIONS",
    "def _read(summary):\n    return summary\ndef compose():\n"
    "    from .compose_heart_rate_range import _read as read_population\n    return read_population(None)",
    "from activity_tracker_portal.compose_heart_rate_range import _read",
    "from . import summary_contract as failure\ndef refuse():\n    failure = _Failure()\n    return failure._name",
    "from . import summary_contract as state\nclass _Refusal(Exception):\n    pass\ndef read():\n    try:\n"
    "        pass\n    except _Refusal as state:\n        return state._detail",
    "from . import summary_contract as reader\ndef compose(reader):\n    return reader._read()",
    "from . import summary_contract\ndef compose():\n    summary_contract = _Local()\n    return summary_contract._x",
    "from . import summary_contract\ndef compose(items):\n    return [summary_contract._x for summary_contract in items]",
    "from . import summary_contract\ndef compose(items):\n    for summary_contract in items:\n        summary_contract._x",
    "from . import summary_contract\ndef compose(path):\n    with open(path) as summary_contract:\n"
    "        return summary_contract._x",
    "from . import summary_contract\ndef compose():\n    if (summary_contract := _Local()):\n"
    "        return summary_contract._x",
    "from . import summary_contract\ndef compose(value):\n    match value:\n        case summary_contract:\n"
    "            return summary_contract._x",
    "from . import summary_contract\nlambda summary_contract: summary_contract._x",
    "from . import summary_contract\nclass summary_contract:\n    _x = 1\nsummary_contract._x",
    "from . import summary_contract\ndef summary_contract():\n    pass\nsummary_contract._x",
    "import importlib\nimportlib.import_module('activity_tracker_portal.summary_contract')",
    "from importlib import import_module as _load_module\n_load_module('json')",
    "from importlib import import_module\nimport_module('activity_tracker_portal.compose_heart_rate_range')",
    # Gate B round 3: relative imports anchored outside the package (Heart Rate C07, Steps stdlib-relative-import);
    # a relative name with no literal package, left to review; the built-in importer on a public module.
    "from importlib import import_module\ndef read():\n    import_module('._parser', 're')",
    "import importlib\nimportlib.import_module('._compiler', package='re')",
    "from importlib import import_module\ndef read(package):\n    import_module('._interpret_projection_json', package)",
    "_package = __import__('activity_tracker_portal.summary_contract')\n_package.summary_contract.build_summary",
    # Class bodies run in order: a use before the class's own later import (Heart Rate C06, Weight X11).
    "import hashlib\nclass _Local:\n    @staticmethod\n    def _digest(data):\n        return hashlib.sha256(data).hexdigest()\n"
    "reader = _Local\nclass _Tools:\n    digest = staticmethod(reader._digest)\n    from . import summary_contract as reader",
    "class _Recipe:\n    def _weight(self):\n        return 1\n_recipe = _Recipe()\nclass _Reader:\n"
    "    record_type = _recipe._weight()\n    from . import summary_contract as _recipe",
    # A global or nonlocal name rebound, by the function that uses it, to the unit's own reader (Sleep).
    "from . import summary_contract as _summary\nclass _Decimal:\n    def _read(self, text):\n        return text\n"
    "def read(text):\n    reader = _summary\n    def parse():\n        nonlocal reader\n        reader = _Decimal()\n"
    "        return reader._read(text)\n    return parse()",
    "from . import summary_contract as _summary\nclass _Decimal:\n    def _read(self, text):\n        return text\n"
    "reader = _summary\ndef read(text):\n    global reader\n    reader = _Decimal()\n    return reader._read(text)",
    # Gate B round 4: names bound to the dependency and to the unit's own helper are uncertain, so these conforming
    # sources are left to review whatever their scope and order (Heart Rate D01, D03, D04, D05); a relative import of
    # the unit's own module (Steps 2, Sleep 2).
    "from . import summary_contract as _S\nclass _LocalReader:\n    @staticmethod\n    def _digest(data):\n"
    "        return data\ndef digest(data):\n    reader = None\n    def select():\n        nonlocal reader\n"
    "        reader = _LocalReader\n    def calculate():\n        nonlocal reader\n        reader = _S\n        select()\n"
    "        return reader._digest(data)\n    return calculate()",
    "from . import summary_contract as _S\nclass _LocalReader:\n    @staticmethod\n    def _digest(data):\n"
    "        return data\nreader = None\ndef choose():\n    def select():\n        global reader\n"
    "        reader = _LocalReader\n    def calculate():\n        global reader\n        reader = _S\n        select()\n"
    "        return reader._digest\n    return calculate()",
    "from . import summary_contract as _S\nclass _LocalReader:\n    @staticmethod\n    def _digest(data):\n"
    "        return data\ndef digest(data):\n    reader = _S\n    def middle():\n        def configure():\n"
    "            nonlocal reader\n            reader = _LocalReader\n        configure()\n    middle()\n"
    "    return reader._digest(data)",
    "from . import summary_contract as _S\nclass _LocalReader:\n    @staticmethod\n    def _digest(data):\n"
    "        return data\nreader = _LocalReader\ndef digest(data):\n    reader = _S\n    class _Choice:\n"
    "        digest = staticmethod(reader._digest)\n        reader = None\n    return _Choice.digest(data)",
    "from importlib import import_module\nimport_module('.compose_heart_rate_range', 'activity_tracker_portal')",
    "__import__('compose_heart_rate_range', {'__package__': 'activity_tracker_portal'}, None, ('_read',), 1)",
    # Gate B round 5: the unit's own reader imported through an unpacked fromlist (Heart Rate P05, P06); declared
    # dependencies through a literal fromlist; the package itself; a shadowed builtin; non-literal shapes, deferred.
    "def compose(summary):\n    options = {'fromlist': ('compose_heart_rate_range',)}\n"
    "    own = __import__('activity_tracker_portal.compose_heart_rate_range', **options)\n    return own._read(summary)",
    "def compose(summary):\n    options = {'fromlist': ('compose_heart_rate_range',)}\n"
    "    own = __import__(name='activity_tracker_portal.compose_heart_rate_range', **options)\n"
    "    return own._read(summary)",
    "__import__('activity_tracker_portal', fromlist=('summary_contract', 'range_summary_contract'))",
    "import activity_tracker_portal",
    "from . import summary_contract\ndef getattr(owner, name):\n    return None\ngetattr(summary_contract, '_encode')",
    "__import__('activity_tracker_portal', fromlist=False)",
    "def read(names):\n    return __import__('activity_tracker_portal', fromlist=names)",
    "def read(args):\n    import importlib\n    return importlib.import_module(*args)",
    # A name bound to a module on one path and to something else on another is uncertain: deferred to review.
    "from . import summary_contract\ndef read(flag):\n    reader = summary_contract if flag else None\n"
    "    return reader._encode",
    "from . import summary_contract\ndef read(flag):\n    if flag:\n        reader = summary_contract\n    else:\n"
    "        reader = _Local()\n    return reader._encode",
)


# One source per binding form Python 3.14 has (Gate B round 5). Each rebinds the dependency alias, so the name becomes
# uncertain and the private access that follows is left to review.
BINDING_FORMS = (
    "summary_contract = object()",
    "summary_contract += 1",
    "summary_contract, other = 1, 2",
    "[summary_contract, other] = 1, 2",
    "first, *summary_contract = 1, 2",
    "for summary_contract in ():\n    pass",
    "async def read():\n    async for summary_contract in source():\n        pass",
    "with open('x') as summary_contract:\n    pass",
    "async def read():\n    async with source() as summary_contract:\n        pass",
    "try:\n    pass\nexcept Exception as summary_contract:\n    pass",
    "try:\n    pass\nexcept* Exception as summary_contract:\n    pass",
    "(summary_contract := 1)",
    "[1 for summary_contract in ()]",
    "del summary_contract",
    "def summary_contract():\n    pass",
    "async def summary_contract():\n    pass",
    "class summary_contract:\n    pass",
    "type summary_contract = int",
    "def read[summary_contract]():\n    pass",
    "class Reader[summary_contract]:\n    pass",
    "type Alias[summary_contract] = list[summary_contract]",
    "def read[**summary_contract]():\n    pass",
    "def read[*summary_contract]():\n    pass",
    "match 1:\n    case summary_contract:\n        pass",
    "match 1:\n    case 1 as summary_contract:\n        pass",
    "match []:\n    case [*summary_contract]:\n        pass",
    "match {}:\n    case {**summary_contract}:\n        pass",
    "def read(summary_contract, /):\n    pass",
    "def read(summary_contract):\n    pass",
    "def read(*summary_contract):\n    pass",
    "def read(*, summary_contract):\n    pass",
    "def read(**summary_contract):\n    pass",
    "lambda summary_contract: None",
    "import json as summary_contract",
    "from json import loads as summary_contract",
    "def read():\n    global summary_contract",
    "def outer():\n    summary_contract = 1\n    def inner():\n        nonlocal summary_contract",
)

# Targets that bind no name: the dependency alias stays certain and the private access is still refused.
NON_BINDING_FORMS = (
    "registry = {}\nregistry[summary_contract.HealthSummary] = 1",
    "holder = object()\nholder.summary_contract = 1",
    "summary_contract: object",
    "registry = {}\ndel registry[summary_contract]",
    "items = [1]\nfor items[0] in ():\n    pass",
)


# Sources that do reach a private dependency name at run time, but only through a name the file binds to a module and
# to something else, or through an anchor that is not literal. The check says nothing about them; they are left to
# implementation review (Residuals). Rounds 2 and 3 refused them by modelling scope and flow, which Gate B round 4
# replaced with the certainty-only rule.
DEFERRED_SOURCES = (
    (
        "from . import summary_contract\ndef read():\n    global alias\n    alias = summary_contract\n"
        "alias = summary_contract\nalias._encode",
        ["alias"],
    ),
    ("__import__('_interpret_projection_json', globals(), None, (), 1)", []),
    (
        "def read(given):\n    reader = None\n    def normalize():\n        nonlocal reader\n"
        "        from . import summary_contract as reader\n        return reader._condition_names(given)\n    return normalize()",
        ["reader"],
    ),
    (
        "from . import summary_contract as _summary\ndef read(given):\n    reader = None\n    def normalize():\n"
        "        nonlocal reader\n        reader = _summary\n        return reader._condition_names(given)\n    return normalize()",
        ["reader"],
    ),
    (
        "reader = None\ndef read(given):\n    global reader\n    from . import summary_contract as reader\n"
        "    return reader._condition_names(given)",
        ["reader"],
    ),
    (
        "from . import summary_contract as _summary\nreader = None\ndef read(given):\n    global reader\n    reader = _summary\n"
        "    return reader._condition_names(given)",
        ["reader"],
    ),
    (
        "from . import summary_contract as _S\nclass _LocalReader:\n    @staticmethod\n    def _digest(data):\n"
        "        return data\ndef digest(data):\n    reader = None\n    def select():\n        nonlocal reader\n"
        "        reader = _S\n    def calculate():\n        nonlocal reader\n        reader = _LocalReader\n        select()\n"
        "        return reader._digest(data)\n    return calculate()",
        ["reader"],
    ),
    # Gate B round 5: a literal private import whose call also unpacks arguments, left to review as a whole.
    ("__import__('activity_tracker_portal._interpret_projection_json', **{})", []),
    (
        "import importlib\nimportlib.import_module('activity_tracker_portal._interpret_projection_json', *())",
        [],
    ),
)


# ---- Caller code that raises (R11) ----


class NamedFailure(str):
    """A failure-name lookalike that also carries caller-owned data."""

    marker: str


class CallerFailure(BaseException):
    """A caller-defined BaseException that is not process control."""


class RaisingIterable:
    """A caller iterable that raises at `iter` or `next`: an exception built beforehand, or what a factory returns.
    `raised` records each object it raised, so a test can check it raised exactly the object under test."""

    def __init__(self, raised, stage: str):
        self.factory = raised if not isinstance(raised, BaseException) else (lambda: raised)
        self.stage = stage
        self.calls = []
        self.raised = []

    def fail(self):
        value = self.factory()
        self.raised.append(value)
        raise value

    def __iter__(self):
        self.calls.append("iter")
        if self.stage == "iter":
            self.fail()
        return self

    def __next__(self):
        self.calls.append("next")
        self.fail()


def module_exception_classes() -> list[type]:
    """The exception classes the unit's module defines, public and private."""
    return [
        value
        for value in vars(unit).values()
        if isinstance(value, type)
        and issubclass(value, BaseException)
        and value.__module__ == unit.__name__
    ]


# How an exception is built depends on what its class is, not on its ancestry (R11). A class private to the unit, or a
# synthetic subclass of one, is allocated by its own built-in allocator, even when it derives from the public failure.
# Only the documented published classes, and synthetic subclasses of them, use the documented constructor, which takes a
# valid failure name. Arguments are set and read back through the base exception's own descriptor.
# The base exception's own `args` descriptor, the very object `BaseException.args` names, typed for the checker:
# arguments are set and read through it, never through a class's own `args`.
BASE_ARGS: Any = vars(BaseException)["args"]

# The published vocabulary of each documented class, by name, from each module's published FAILURES constant.
DOCUMENTED = (
    (RangeSummaryFailure, range_summary_contract.FAILURES),
    (SummaryContractFailure, summary_contract.FAILURES),
    (HeartRateRangeFailure, FAILURES),
)


def optional_operation(operation) -> str | None:
    """Run an optional change to a dependency refusal, with every follow-up read it needs, inside one guard.

    Returns None when it took effect, or the reason to skip the sub-case: any non-control BaseException from the change
    or its verification, including an exception group and a getter's KeyError, IndexError, or ValueError, or a
    verification that returns true (the attribute is still there). Direct process control propagates unchanged."""
    try:
        still_there = operation()
    except KeyboardInterrupt, SystemExit, GeneratorExit:
        raise
    except BaseException as error:  # every other refusal is reported as a visible skip
        return type(error).__name__
    return "the change did not take effect" if still_there else None


def implementation_private(cls: type) -> bool:
    """Whether `cls` is, or derives from, a class private to the unit's module."""
    return any(
        klass.__module__ == unit.__name__ and klass.__name__.startswith("_")
        for klass in cls.__mro__
    )


def allocate(cls: type):
    """An uninitialized instance of `cls`, from the first `__new__` in its MRO that is not written in Python: the
    allocator of its built-in exception layout (BaseException, ValueError, OSError, and so on)."""
    for klass in cls.__mro__:
        new = vars(klass).get("__new__")
        if new is None or isinstance(new, (staticmethod, classmethod, types.FunctionType)):
            continue
        return new(cls)
    raise TypeError(f"no built-in allocator for {cls.__name__}")


def forge(cls: type, *args):
    """An instance of `cls` whose base `args` are exactly `args`, checked to be of that exact type.

    A documented published class, or a synthetic subclass of one, is built only through its documented constructor,
    with a failure name from its published vocabulary: the one given, when `args` is exactly that name, and otherwise
    the vocabulary's first, after which `args` are installed through the base descriptor. No other attribute is
    touched. Any other class, the unit's private refusal and its subclasses included, is allocated without its own
    `__new__` or `__init__`."""
    vocabulary = (
        None
        if implementation_private(cls)
        else next((names for base, names in DOCUMENTED if issubclass(cls, base)), None)
    )
    if vocabulary is not None:
        named = len(args) == 1 and type(args[0]) is str and args[0] in vocabulary
        value = cls(args[0] if named else vocabulary[0])
        BASE_ARGS.__set__(value, args)
    else:
        value = allocate(cls)
        BASE_ARGS.__set__(value, args)
    if type(value) is not cls:
        raise TypeError(f"forging {cls.__name__} gave {type(value).__name__}")
    if BASE_ARGS.__get__(value) != args:
        raise TypeError(f"forging {cls.__name__} did not keep its arguments")
    return value


def recording_exception(base, calls: list):
    """An instance of a new subclass of `base` whose `__str__`, `__repr__`, `__getattribute__`, `__eq__`, `__hash__`,
    `args`, and `__class__` record their use and raise. The unit may check its exact type and nothing else (R11).

    The exception is built and initialized as a plain subclass first, so no constructor meets a hook; only then is its
    class switched to the recording subclass, which adds nothing to the instance layout."""

    def record(name):
        def hook(*args, **kwargs):
            calls.append(name)
            raise ValueError(MARKER_TEXT)

        return hook

    plain = type("Plain" + base.__name__, (base,), {})
    value = forge(plain, MARKER_TEXT)
    namespace = {
        name: record(name)
        for name in ("__str__", "__repr__", "__getattribute__", "__eq__", "__hash__")
    }
    namespace["args"] = property(record("args"))
    namespace["__class__"] = property(record("__class__"))
    recording = type("Recording" + base.__name__, (plain,), namespace)
    object.__setattr__(value, "__class__", recording)
    if type(value) is not recording or calls:
        raise TypeError(f"arming a recording {base.__name__} failed")
    return value


def recording_object(calls: list):
    """An object whose `__str__`, `__repr__`, `__eq__`, `__hash__`, and `__getattribute__` record their use and raise."""

    def record(name):
        def hook(*args, **kwargs):
            calls.append(name)
            raise ValueError(MARKER_TEXT)

        return hook

    subtype = type(
        "RecordingPayload",
        (),
        {
            name: record(name)
            for name in ("__str__", "__repr__", "__eq__", "__hash__", "__getattribute__")
        },
    )
    return object.__new__(subtype)


def namespace_of(value) -> types.SimpleNamespace:
    """A duck-typed copy of a dataclass instance, over its public field list only."""
    return types.SimpleNamespace(
        **{item.name: getattr(value, item.name) for item in dataclasses.fields(value)}
    )


def plain(value):
    """A value rendered through its public dataclass fields, never through a dependency's own representation."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return [type(value).__name__] + [
            [item.name, plain(getattr(value, item.name))] for item in dataclasses.fields(value)
        ]
    if isinstance(value, (tuple, list)):
        return [plain(item) for item in value]
    if isinstance(value, date):
        return [type(value).__name__, value.isoformat()]
    if isinstance(value, Fraction):
        return ["Fraction", value.numerator, value.denominator]
    return [type(value).__name__, value]


def poisoned(base, attribute: str):
    """An instance of a new subclass of `base` whose `attribute` raises once read."""

    def explode(*args):
        raise ValueError(MARKER_TEXT)

    subtype = type("PoisonedFailure", (base,), {})
    value = forge(subtype, MARKER_TEXT)
    setattr(subtype, attribute, explode if attribute == "__str__" else property(explode))
    return value


# ---- Scenario shared by the determinism and purity tests ----


def scenario_inputs() -> dict:
    """Valid ranges and refusals. Days are built before any call; explicit offsets only, so building them reads no
    time-zone data."""
    derived_week = [
        derived_day(D - 3 * DAY, "group", ("refresh-failed",)),
        derived_day(D - 2 * DAY, "tie"),
        derived_day(D - DAY, "two-origins"),
        derived_day(D, "extremes", frozenset(PUBLICATION_NAMES[:4])),
        derived_day(D + 2 * DAY, "empty"),
        derived_day(D + 3 * DAY, "policy-excludes"),
    ]
    rng = random.Random(SEED)
    month = range_summary_contract.preset_period(30, TODAY)
    specs = random_specs(rng, model_dates(month.first_date, month.last_date), 0.8, big=0.2)
    generated = [
        make_day(spec, frozenset(spec.publication) if index % 2 else set(spec.publication))
        for index, spec in enumerate(specs)
    ]
    good = make_day(DaySpec(date(2026, 11, 23)))
    later = make_day(DaySpec(date(2026, 11, 25), "missing"))
    refused = [
        (WEEK, [later, good]),
        (WEEK, {"days": good}),
        (WEEK, [with_body(good, body_of(1, 70, 60, 80))]),
        (WEEK, [forged(good, digest=sha(b"other"))]),
        (WEEK, [forged(good, derivation_version="derive-heart-rate-summary@2"), later]),
        (WEEK, [RangeDay(good.summary, iter(["conflicted"]))]),
    ]
    return {
        "valid": [(custom(D - 3 * DAY, D + 3 * DAY), derived_week), (month, generated), (WEEK, [])],
        "refused": refused,
        "defect": (WEEK, [good]),
    }


def render_population(population):
    if population is None:
        return None
    return [
        [type(getattr(population, name)).__name__ for name in POPULATION_FIELDS],
        population.sample_count,
        population.sum_beats_per_minute,
        [population.mean_beats_per_minute.numerator, population.mean_beats_per_minute.denominator],
        population.minimum_beats_per_minute,
        population.maximum_beats_per_minute,
        population.duplicate_groups,
        population.duplicate_group_members,
    ]


def render(result: HeartRateRange) -> list:
    return [
        type(result).__name__,
        result.composition_version,
        plain(result.range_summary),
        [
            [
                entry.local_date.isoformat(),
                entry.primary_state,
                list(entry.evidence_conditions),
                list(entry.publication_conditions),
                render_population(entry.population),
            ]
            for entry in result.days
        ],
        render_population(result.population),
    ]


def scenario_text(inputs: dict) -> str:
    """Every scenario composed, rendered as text for comparison across processes."""
    out = []
    for period, days in inputs["valid"]:
        out.append(render(compose(period, days)))
        out.append(render(compose(period, iter(days))))
    for period, days in inputs["refused"]:
        try:
            compose(period, days)
            out.append("no failure")
        except HeartRateRangeFailure as failure:
            out.append(list(failure.args))
    with summarize_stand_in(raising(lambda: ValueError(MARKER_TEXT))):
        try:
            compose(*inputs["defect"])
            out.append("no failure")
        except HeartRateRangeFailure as failure:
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


# ---- Health-data-free failures (R11) ----


def referents(value) -> list:
    """The objects `value` holds, for the kinds of holder the walker can open (R11).

    Containers, dict views, dataclasses, objects with a `__dict__` or `__slots__`, exceptions (their arguments,
    context, cause, and traceback), tracebacks and frames (their locals), generators and coroutines (their frame's
    locals), functions (defaults, keyword defaults, and closure cells), cells, bound methods (`__self__` and
    `__func__`), built-in bound methods and method wrappers (`__self__`), `functools.partial`, weak references, and
    built-in iterators whose `__reduce__` names what they iterate. It cannot open itertools iterators, which lost
    `__reduce__` in Python 3.14, or other C-level objects that expose nothing (Residuals).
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
    """Whether `value` is, or holds through the referents above, one of the forbidden objects."""
    if id(value) in forbidden:
        return True
    if depth > 16 or id(value) in seen:
        return False
    seen.add(id(value))
    return any(held(item, forbidden, seen, depth + 1) for item in referents(value))


# Strings the unit's own constants and dependencies may share with the input by interning; holding one says nothing
# about the input.
SHARED_TEXT = frozenset(
    STATE_NAMES
    + EVIDENCE_NAMES
    + PUBLICATION_NAMES
    + PERIOD_KIND_NAMES
    + STANDING_NAMES
    + (
        HR_MEASURE,
        HR_RECORD_TYPE,
        DERIVE_V1,
        PROCESSOR_V1,
        SUMMARY_V1,
        RANGE_V1,
        "none",
        "iter",
        "next",
    )
)


def input_objects(arguments: dict, extra=()) -> set[int]:
    """Identities of the arguments, their elements, and the non-trivial values inside them."""
    objects = list(extra)

    def add(value, depth: int = 0) -> None:
        if (
            value is None
            or isinstance(value, (bool, type))
            or (type(value) is int and -5 <= value <= 256)
        ):
            return
        if isinstance(value, str) and value in SHARED_TEXT:
            return
        objects.append(value)
        if depth > 8:
            return
        if isinstance(value, (list, tuple, set, frozenset)):
            for item in value:
                add(item, depth + 1)
        elif isinstance(value, dict):
            for key, item in value.items():
                add(key, depth + 1)
                add(item, depth + 1)
        elif dataclasses.is_dataclass(value) and not isinstance(value, type):
            for item in dataclasses.fields(value):
                add(getattr(value, item.name), depth + 1)
        elif isinstance(value, (types.SimpleNamespace, RaisingIterable)):
            for item in vars(value).values():
                add(item, depth + 1)

    for value in arguments.values():
        add(value)
    return {id(item) for item in objects}


def marker_spec(**changes) -> DaySpec:
    return DaySpec(
        MARKER_DATE,
        "measured",
        MARKER_FIGURES,
        installation=MARKER_INSTALLATION,
        first_id=MARKER_RECORD,
        **changes,
    )


MARKER_PERIOD_FIRST = date(1987, 6, 1)


def marker_arguments(**changes) -> dict:
    """Valid arguments carrying every marker, built fresh."""
    earlier = make_day(
        DaySpec(
            MARKER_PERIOD_FIRST + DAY,
            "partial",
            MARKER_FIGURES,
            installation=MARKER_INSTALLATION,
            first_id=MARKER_RECORD + 10,
        ),
        ["refresh-failed", "conflicted"],
    )
    missing = make_day(
        DaySpec(MARKER_PERIOD_FIRST + 2 * DAY, "missing", installation=MARKER_INSTALLATION)
    )
    marked = make_day(marker_spec(), ["superseded"])
    arguments = {
        "period": custom(MARKER_PERIOD_FIRST, MARKER_DATE),
        "days": [earlier, missing, marked],
    }
    arguments.update(changes)
    return arguments


def marker_failure_cases() -> list:
    """Each refused call among marker arguments: (name, failure, arguments, stand-in or None, extra objects)."""
    base = marker_arguments()
    earlier, missing, marked = base["days"]
    payload = {"synthetic": MARKER_TEXT, "date": MARKER_DATE}

    def days(*items) -> dict:
        return marker_arguments(days=list(items))

    def body(raw: bytes) -> dict:
        return days(earlier, missing, with_body(marked, raw))

    marker_body = body_of(*MARKER_FIGURES)
    cases = [
        ("days is text", INVALID, marker_arguments(days=MARKER_TEXT + "1987-06-05"), None, ()),
        ("days is a mapping", INVALID, marker_arguments(days={MARKER_DATE: marked}), None, ()),
        (
            "period is a tuple",
            INVALID,
            marker_arguments(period=("custom", MARKER_PERIOD_FIRST, MARKER_DATE)),
            None,
            (),
        ),
        (
            "period is inconsistent",
            INVALID,
            marker_arguments(period=RangePeriod("iso-week", MARKER_DATE, MARKER_DATE)),
            None,
            (),
        ),
        (
            "date outside the period",
            INVALID,
            marker_arguments(period=custom(MARKER_PERIOD_FIRST, MARKER_DATE - DAY)),
            None,
            (),
        ),
        ("dates out of order", INVALID, days(marked, earlier), None, ()),
        ("repeated date", INVALID, days(earlier, marked, marked), None, ()),
        (
            "unknown publication condition",
            INVALID,
            days(earlier, RangeDay(marked.summary, [MARKER_INSTALLATION])),
            None,
            (),
        ),
        (
            "publication conditions as a generator",
            INVALID,
            days(earlier, RangeDay(marked.summary, (name for name in ("superseded",)))),
            None,
            (),
        ),
        (
            "installation identity as a str subclass",
            INVALID,
            days(
                earlier,
                forged(
                    marked,
                    watermark=dataclasses.replace(
                        marked.summary.header.watermark,
                        positions=(
                            dataclasses.replace(
                                marked.summary.header.watermark.positions[0],
                                installation_id=NamedFailure(MARKER_INSTALLATION),
                            ),
                        ),
                    ),
                ),
            ),
            None,
            (),
        ),
        (
            "coverage count as a bool",
            INVALID,
            days(
                earlier,
                forged(
                    marked,
                    coverage=dataclasses.replace(marked.summary.header.coverage, contributing=True),
                ),
            ),
            None,
            (),
        ),
        (
            "watermark time not UTC",
            INVALID,
            days(
                earlier,
                forged(
                    marked,
                    watermark=dataclasses.replace(
                        marked.summary.header.watermark,
                        positions=(
                            dataclasses.replace(
                                marked.summary.header.watermark.positions[0],
                                receipt_time=datetime(
                                    1987, 6, 5, 3, 4, tzinfo=timezone(timedelta(hours=2))
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            None,
            (),
        ),
        (
            "non-canonical body",
            INVALID,
            body(marker_body.replace(b":7314159", b": 7314159")),
            None,
            (),
        ),
        ("unattainable figures", INVALID, body(body_of(1, 7314159, 1, 300)), None, ()),
        (
            "beats per minute out of range",
            INVALID,
            body(body_of(24382, 7314159, 0, 300, 13579, 86420)),
            None,
            (),
        ),
        (
            "groups above the count",
            INVALID,
            body(body_of(24382, 7314159, 1, 300, 24383, 86420)),
            None,
            (),
        ),
        (
            "body digest mismatch",
            INVALID,
            days(earlier, missing, forged(marked, digest=sha(marker_body + b" "))),
            None,
            (),
        ),
        (
            "valued day without a body",
            INVALID,
            days(earlier, missing, forged(marked, body=None, digest=None)),
            None,
            (),
        ),
        (
            "day without a value with a body",
            INVALID,
            days(earlier, with_body(missing, marker_body), marked),
            None,
            (),
        ),
        (
            "caller iterable raises",
            INVALID,
            marker_arguments(days=RaisingIterable(lambda: ValueError(payload), "next")),
            None,
            (payload,),
        ),
        (
            "unsupported derivation",
            UNSUPPORTED,
            days(earlier, missing, forged(marked, derivation_version=MARKER_DERIVATION)),
            None,
            (),
        ),
        (
            "summarize_range raises a ValueError",
            VIOLATED,
            marker_arguments(),
            raising(ValueError(MARKER_TEXT, payload)),
            (payload,),
        ),
        (
            "summarize_range returns a subclass",
            VIOLATED,
            marker_arguments(),
            returning(as_subclass),
            (),
        ),
    ]
    return cases


# ---- Hostile subclasses (R11) ----

HOOKS = ("__eq__", "__hash__", "__len__", "__bool__", "__lt__", "__getattribute__")


def hostile_copy(value, calls: list):
    """A copy of `value` whose type is a new subclass of its type, and a function that arms the subclass's hooks."""
    base = type(value)
    subtype = type("Hostile" + base.__name__, (base,), {})
    if dataclasses.is_dataclass(value):
        copy_ = subtype(
            **{item.name: getattr(value, item.name) for item in dataclasses.fields(value)}
        )
    elif base is datetime:
        copy_ = subtype(
            value.year,
            value.month,
            value.day,
            value.hour,
            value.minute,
            value.second,
            value.microsecond,
            tzinfo=value.tzinfo,
        )
    elif base is date:
        copy_ = subtype(value.year, value.month, value.day)
    else:
        copy_ = subtype(value)

    def arm(hook: str, raised) -> None:
        def recorder(*args, **kwargs):
            calls.append(hook)
            raise raised(MARKER_TEXT)

        setattr(subtype, hook, recorder)
        if base in (tuple, list, set, frozenset):
            subtype.__iter__ = recorder

    return copy_, arm


def hostile_variants(day: RangeDay, period: RangePeriod, calls: list):
    """(label, period, days, arm) for one hostile value at each field the arguments reach."""
    summary, header = day.summary, day.summary.header
    coverage, watermark = header.coverage, header.watermark
    position = watermark.positions[0]
    out = []

    def add(label, value, place):
        copy_, arm = hostile_copy(value, calls)
        new_period, new_day = place(copy_)
        out.append((label, new_period, [new_day], arm))

    def in_header(**changes):
        return period, forged(day, **changes)

    add("period", period, lambda v: (v, day))
    for name in ("kind", "first_date", "last_date"):
        add(
            f"period.{name}",
            getattr(period, name),
            lambda v, n=name: (dataclasses.replace(period, **{n: v}), day),
        )
    add("day", day, lambda v: (period, v))
    for container in (list, tuple, set, frozenset):
        add(
            f"publication_conditions as {container.__name__}",
            container(["conflicted"]),
            lambda v: (period, RangeDay(summary, v)),
        )
    add("publication condition", "conflicted", lambda v: (period, RangeDay(summary, [v])))
    add("summary", summary, lambda v: (period, RangeDay(v, day.publication_conditions)))
    for name in ("header_bytes", "evidence_bytes", "body_bytes", "summary_sha256"):
        add(
            f"summary.{name}",
            getattr(summary, name),
            lambda v, n=name: (
                period,
                RangeDay(dataclasses.replace(summary, **{n: v}), day.publication_conditions),
            ),
        )
    add(
        "header",
        header,
        lambda v: (
            period,
            RangeDay(dataclasses.replace(summary, header=v), day.publication_conditions),
        ),
    )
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
        "body_sha256",
    ):
        add(f"header.{name}", getattr(header, name), lambda v, n=name: in_header(**{n: v}))
    add("header.source_selection_policy", 7, lambda v: in_header(source_selection_policy=v))
    add(
        "fallback identity",
        "policy-synthetic",
        lambda v: in_header(fallback_timezone_identities=(v,)),
    )
    add("evidence condition", "duplicate-grouped", lambda v: in_header(evidence_conditions=(v,)))
    for name in ("contributing", "quarantined"):
        add(
            f"coverage.{name}",
            getattr(coverage, name),
            lambda v, n=name: in_header(coverage=dataclasses.replace(coverage, **{n: v})),
        )
    for name in ("positions", "evidence_set_sha256"):
        add(
            f"watermark.{name}",
            getattr(watermark, name),
            lambda v, n=name: in_header(watermark=dataclasses.replace(watermark, **{n: v})),
        )
    add(
        "position",
        position,
        lambda v: in_header(watermark=dataclasses.replace(watermark, positions=(v,))),
    )
    for name in ("installation_id", "sequence", "receipt_time", "processed_at"):
        add(
            f"position.{name}",
            getattr(position, name),
            lambda v, n=name: in_header(
                watermark=dataclasses.replace(
                    watermark, positions=(dataclasses.replace(position, **{n: v}),)
                )
            ),
        )
    return out


COVERAGE_FIELDS = (
    "contributing",
    "unresolved",
    "in_conflict",
    "policy_pending",
    "failed",
    "quarantined",
)


def wrong_type_variants(day: RangeDay, period: RangePeriod) -> list:
    """(label, period, days) for one value of a wrong exact type at every field the arguments reach (R11).

    Each value is a built-in or a stand-in that compares and hashes like an ordinary value, so only a check of the
    field's own type refuses it: `str` where `bytes` belongs and back, `int` where `str` belongs, `bool` where `int`
    belongs, a list where a tuple belongs, a duck-typed namespace where a class belongs, and `None` where a field
    does not allow it."""
    summary, header = day.summary, day.summary.header
    coverage, watermark = header.coverage, header.watermark
    position = watermark.positions[0]
    out = []

    def head(label, **changes):
        out.append((label, period, [forged(day, **changes)]))

    def body(label, **changes):
        out.append(
            (
                label,
                period,
                [RangeDay(dataclasses.replace(summary, **changes), day.publication_conditions)],
            )
        )

    def at_position(label, **changes):
        head(
            label,
            watermark=dataclasses.replace(
                watermark, positions=(dataclasses.replace(position, **changes),)
            ),
        )

    for name, value in (
        ("kind", b"custom"),
        ("kind", None),
        ("kind", 7),
        ("first_date", datetime(2026, 11, 22)),
        ("first_date", "2026-11-22"),
        ("first_date", None),
        ("last_date", datetime(2026, 11, 28)),
        ("last_date", TODAY.toordinal()),
        ("last_date", None),
    ):
        out.append(
            (f"period.{name} = {value!r}", dataclasses.replace(period, **{name: value}), [day])
        )
    for value in (None, namespace_of(period), (period.kind, period.first_date, period.last_date)):
        out.append((f"period = {type(value).__name__}", value, [day]))
    for value in (None, namespace_of(summary), dataclasses.astuple(summary)):
        out.append(
            (
                f"summary = {type(value).__name__}",
                period,
                [RangeDay(value, day.publication_conditions)],  # ty: ignore[invalid-argument-type] - wrong type on purpose
            )
        )
    for name in ("header_bytes", "evidence_bytes", "body_bytes"):
        original = getattr(summary, name)
        for value in (original.decode(), bytearray(original), memoryview(original), 5):
            body(f"summary.{name} = {type(value).__name__}", **{name: value})
    for name in ("header_bytes", "evidence_bytes"):
        body(f"summary.{name} = None", **{name: None})
    for value in (summary.summary_sha256.encode(), int(summary.summary_sha256, 16), None):
        body(f"summary.summary_sha256 = {type(value).__name__}", summary_sha256=value)
    for value in (None, namespace_of(header)):
        body(f"header = {type(value).__name__}", header=value)
    for name in (
        "contract_version",
        "derivation_version",
        "measure",
        "record_type",
        "processor_version",
        "primary_state",
    ):
        for value in (getattr(header, name).encode(), 1, None):
            head(f"header.{name} = {type(value).__name__}", **{name: value})
    for value in (datetime(2026, 11, 23), "2026-11-23", header.local_date.toordinal(), None):
        head(f"header.local_date = {type(value).__name__}", local_date=value)
    for value in (True, False, 7.0, "7"):
        head(f"header.source_selection_policy = {value!r}", source_selection_policy=value)
    for name, good in (
        ("fallback_timezone_identities", "policy-synthetic"),
        ("evidence_conditions", "equal-time-conflict"),
    ):
        for value in ([good], None, (good, 5), (good.encode(),), (None,), good):
            head(f"header.{name} = {value!r}", **{name: value})
    for value in (None, dataclasses.astuple(coverage), namespace_of(coverage)):
        head(f"header.coverage = {type(value).__name__}", coverage=value)
    for name in COVERAGE_FIELDS:
        for value in (
            True,
            False,
            float(getattr(coverage, name)),
            str(getattr(coverage, name)),
            None,
        ):
            head(
                f"coverage.{name} = {value!r}",
                coverage=dataclasses.replace(coverage, **{name: value}),
            )
    for value in (None, dataclasses.astuple(watermark), namespace_of(watermark)):
        head(f"header.watermark = {type(value).__name__}", watermark=value)
    for value in (
        list(watermark.positions),
        None,
        (dataclasses.astuple(position),),
        (None,),
        (namespace_of(position),),
    ):
        head(
            f"watermark.positions = {value!r}"[:80],
            watermark=dataclasses.replace(watermark, positions=value),
        )
    for value in (
        watermark.evidence_set_sha256.encode(),
        int(watermark.evidence_set_sha256, 16),
        None,
    ):
        head(
            f"watermark.evidence_set_sha256 = {type(value).__name__}",
            watermark=dataclasses.replace(watermark, evidence_set_sha256=value),
        )
    for value in (position.installation_id.encode(), 1, None):
        at_position(f"position.installation_id = {type(value).__name__}", installation_id=value)
    for value in (True, float(position.sequence), str(position.sequence), None):
        at_position(f"position.sequence = {value!r}", sequence=value)
    for name in ("receipt_time", "processed_at"):
        moment = getattr(position, name)
        for value in (moment.date(), moment.isoformat(), int(moment.timestamp()), None):
            at_position(f"position.{name} = {type(value).__name__}", **{name: value})
    digest = cast(str, header.body_sha256)
    for value in (digest.encode(), int(digest, 16)):
        head(f"header.body_sha256 = {type(value).__name__}", body_sha256=value)
    return out


# ---- Checks ----


class Checks(unittest.TestCase):
    maxDiff = None

    def refused(self, expected: str, period, days) -> HeartRateRangeFailure:
        with self.assertRaises(HeartRateRangeFailure) as caught:
            compose(period, days)
        failure = caught.exception
        self.assertIs(type(failure), HeartRateRangeFailure)
        self.assertEqual(failure.args, (expected,))
        self.assertIs(failure.failure, FAILURES[FAILURES.index(expected)])
        self.assertIsNone(failure.__cause__)
        self.assertIsNone(failure.__context__)
        return failure

    def assert_types(self, result: HeartRateRange) -> None:
        self.assertIs(type(result), HeartRateRange)
        self.assertIs(type(result.composition_version), str)
        self.assertIs(type(result.range_summary), RangeSummary)
        self.assertIs(type(result.days), tuple)
        for entry in result.days:
            self.assertIs(type(entry), HeartRateDay)
            self.assertIs(type(entry.local_date), date)
            self.assertIs(type(entry.primary_state), str)
            for name in ("evidence_conditions", "publication_conditions"):
                self.assertIs(type(getattr(entry, name)), tuple, name)
                for item in getattr(entry, name):
                    self.assertIs(type(item), str)
            self.assert_population_types(entry.population)
        self.assert_population_types(result.population)

    def assert_population_types(self, population) -> None:
        if population is None:
            return
        self.assertIs(type(population), SamplePopulation)
        for name in POPULATION_FIELDS:
            expected = Fraction if name == "mean_beats_per_minute" else int
            self.assertIs(type(getattr(population, name)), expected, name)
        mean = population.mean_beats_per_minute
        self.assertIs(type(mean.numerator), int)
        self.assertIs(type(mean.denominator), int)
        self.assertGreater(mean.denominator, 0)
        self.assertEqual(Fraction(mean.numerator, mean.denominator), mean)
        self.assertEqual(math.gcd(mean.numerator, mean.denominator), 1)

    def composed(self, period: RangePeriod, specs, days=None, publications=None) -> HeartRateRange:
        """Compose the fixtures' days, check every field and type against the model, and return the result."""
        result = compose(period, [make_day(spec) for spec in specs] if days is None else days)
        self.assert_types(result)
        self.assertEqual(result, expected_range(period, specs, publications))
        return result

    def forged(self, cls: type, *args):
        """`forge(cls, *args)`. Where the unit's own private class cannot be forged, the sub-case is skipped with its
        reason, never counted as passing; every public and synthetic exception must forge."""
        try:
            return forge(cls, *args)
        except Exception as error:  # the reason is reported
            if cls.__module__ == unit.__name__ and cls.__name__.startswith("_"):
                self.skipTest(
                    f"cannot forge the unit's private {cls.__name__}: {type(error).__name__}: {error}"
                )
            raise

    def raised_exactly(self, source, value) -> None:
        """The iterable or stand-in raised exactly `value`, once: no error while building it stood in for it."""
        self.assertEqual(len(source.raised), 1)
        self.assertIs(source.raised[0], value)

    def assert_marker_free(self, text: str) -> None:
        for marker in MARKER_TEXTS:
            self.assertNotIn(marker, text)

    def captured(self, arguments: dict, stand_in=None) -> HeartRateRangeFailure:
        # assertRaises clears the traceback, so the failure is caught by hand while its traceback is attached.
        context = (
            summarize_stand_in(stand_in) if stand_in is not None else contextlib.nullcontext([])
        )
        before = len(getattr(stand_in, "raised", ()))
        with context as calls:
            try:
                compose_heart_rate_range(**arguments)
            except HeartRateRangeFailure as failure:
                if stand_in is not None:
                    self.assertTrue(calls, "the stand-in was not called through its module")
                if hasattr(stand_in, "raised"):
                    # The stand-in raised exactly one object in this call, and it is the one prepared for it.
                    self.assertEqual(len(stand_in.raised), before + 1)
                    if stand_in.prepared is not None:
                        self.assertIs(stand_in.raised[-1], stand_in.prepared)
                return failure
        self.fail("compose_heart_rate_range did not raise HeartRateRangeFailure")

    def check_failure(
        self, failure: HeartRateRangeFailure, expected: str, arguments: dict, extra=()
    ) -> None:
        self.assertIs(type(failure), HeartRateRangeFailure)
        self.assertEqual(failure.args, (expected,))
        # The very string object in FAILURES, as name and as the only argument.
        self.assertIs(failure.failure, FAILURES[FAILURES.index(expected)])
        self.assertIs(failure.args[0], failure.failure)
        self.assertEqual(vars(failure), {"failure": failure.failure})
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
        self.assertFalse(
            held(vars(failure), forbidden, set()), "an attribute of the failure holds input"
        )
        self.assertFalse(held(failure.args, forbidden, set()), "the failure's arguments hold input")
        # The caller's own frames, in this file, hold its input; every frame after them belongs to the call.
        tb = failure.__traceback__
        while tb is not None and os.path.realpath(tb.tb_frame.f_code.co_filename) == THIS_FILE:
            tb = tb.tb_next
        self.assertIsNotNone(tb, "the failure has no frame of the unit")
        rendered = "".join(
            traceback.TracebackException(type(failure), failure, tb, capture_locals=True).format()
        )
        self.assert_marker_free(rendered)
        while tb is not None:
            for local, value in tb.tb_frame.f_locals.items():
                self.assertFalse(
                    held(value, forbidden, set()), f"{tb.tb_frame.f_code.co_name}: {local}"
                )
            tb = tb.tb_next

    def check_in_contexts(self, case_factory, expected: str) -> None:
        """The failure is checked when the call is made normally and inside callers' exception handlers. Each call
        gets fresh arguments, stand-in, and extra objects from one build, so the walker knows every input object."""
        for context in ("none", "ValueError", "JSONDecodeError", "RangeSummaryFailure"):
            with self.subTest(context=context):
                arguments, stand_in, extra = case_factory()
                if context == "none":
                    failure = self.captured(arguments, stand_in)
                elif context == "ValueError":
                    try:
                        raise ValueError(MARKER_TEXT, MARKER_DATE, arguments)
                    except ValueError:
                        failure = self.captured(arguments, stand_in)
                elif context == "JSONDecodeError":
                    try:
                        json.loads('{"health": "' + MARKER_TEXT + '", "date": "1987-06-05",}')
                    except json.JSONDecodeError:
                        failure = self.captured(arguments, stand_in)
                else:
                    try:
                        raise forge(RangeSummaryFailure, MARKER_TEXT)
                    except RangeSummaryFailure:
                        failure = self.captured(arguments, stand_in)
                self.check_failure(failure, expected, arguments, extra)


# ---- R1 ----


class R1GovernedScopeContract(unittest.TestCase):
    def test_contract_shape_and_dependencies(self) -> None:
        self.assertEqual(
            (CONTRACT["contract_schema"], CONTRACT["scope"], CONTRACT["version"], CONTRACT["kind"]),
            (1, "compose-heart-rate-range", "1", "leaf"),
        )
        self.assertEqual(
            CONTRACT["dependencies"],
            [
                {"scope": "range-summary-contract", "version": "1"},
                {"scope": "derive-heart-rate-summary", "version": "1"},
                {"scope": "summary-contract", "version": "1"},
            ],
        )
        self.assertEqual(
            [(item["name"], item["outcome"]) for item in CONTRACT["named_failures"]],
            [
                (INVALID, "invariant-refusal"),
                (UNSUPPORTED, "refusal"),
                (VIOLATED, "invariant-refusal"),
            ],
        )
        self.assertEqual(
            [item["name"] for item in CONTRACT["inputs"]],
            ["range_period", "daily_heart_rate_summaries", "publication_conditions"],
        )
        self.assertEqual({item["mode"] for item in CONTRACT["inputs"]}, {"pure"})
        self.assertEqual(
            [item["name"] for item in CONTRACT["outputs"]],
            ["heart_rate_range", "heart_rate_range_failure"],
        )
        self.assertEqual(CONTRACT["observable_effects"], [])
        oracle = CONTRACT["acceptance_oracle"]
        self.assertEqual(oracle["specification"], "packs/compose-heart-rate-range-1.spec.md")
        self.assertEqual(
            oracle["executable_tests"],
            {"python": "tests/acceptance/test_compose_heart_rate_range_1.py"},
        )
        self.assertEqual(oracle["runner"], "tests/acceptance/run_compose_heart_rate_range_1.sh")
        self.assertEqual(oracle["languages"], ["python"])

    def test_effects_declaration_is_empty(self) -> None:
        self.assertEqual(EFFECTS, {"effects_format": 1, "effects": []})

    def test_scope_map_row_does_not_contradict_contract(self) -> None:
        row = next(
            line
            for line in SCOPE_MAP.splitlines()
            if line.startswith("| `compose-heart-rate-range` |")
        )
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        self.assertEqual(cells[1], "leaf")
        self.assertEqual(
            set(re.findall(r"`([a-z0-9-]+)`", cells[-1])),
            {item["scope"] for item in CONTRACT["dependencies"]},
        )
        # Decisions 7, 8, and 10: the exact mean, the global extrema, and one entry per given day.
        for words in (
            "Exact sample-weighted mean",
            "sample count",
            "global minimum and maximum",
            "one entry per given day",
            "no averaging of daily means",
            "time weighting",
            "interpolation",
        ):
            self.assertIn(words, cells[4])
        self.assertIn("exact sums, counts, minima, and maxima", cells[3])


# ---- R2 ----


class R2PureAndDeterministic(Checks):
    def test_same_input_gives_equal_results(self) -> None:
        inputs = scenario_inputs()
        for period, days in inputs["valid"]:
            with self.subTest(period=period.kind, days=len(days)):
                first, second = compose(period, days), compose(period, days)
                self.assertEqual(first, second)
                self.assertEqual(render(first), render(second))
                # Equal days in other containers, other objects, and other condition collections give equal results.
                rebuilt = [
                    RangeDay(dataclasses.replace(day.summary), list(day.publication_conditions) * 2)
                    for day in days
                ]
                for variant in (
                    tuple(days),
                    iter(days),
                    (day for day in days),
                    rebuilt,
                    collections.deque(days),
                    [
                        RangeDay(
                            day.summary, tuple(sorted(day.publication_conditions, reverse=True))
                        )
                        for day in days
                    ],
                    [RangeDay(day.summary, frozenset(day.publication_conditions)) for day in days],
                ):
                    self.assertEqual(compose(period, variant), first)
        self.assertEqual(scenario_text(inputs), scenario_text(scenario_inputs()))

    def test_result_ignores_host_timezone_locale_and_hash_seed(self) -> None:
        expected = scenario_text(scenario_inputs())
        code = "import test_compose_heart_rate_range_1 as t; print(t.scenario_text(t.scenario_inputs()))"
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
import activity_tracker_portal.range_summary_contract
import activity_tracker_portal.derive_heart_rate_summary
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
        # Only the calls are recorded; a module's own top-level code may read the environment while it is imported.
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
    # Whole-mapping reads: copies, views, comparison, and dict(...) or {**m}, which use keys() and lookups.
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
    def __or__(self, other):
        self.note("*"); return self.inner | other
    def __ror__(self, other):
        self.note("*"); return other | self.inner
    __hash__ = None
    def __getattr__(self, name):
        # Anything else the real mapping offers (its data, encodings) is a read of the whole mapping.
        if name in ("inner", "reads"):
            raise AttributeError(name)
        self.note("*"); return getattr(self.inner, name)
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
# Both the text mapping and, where the platform has one, the bytes mapping are replaced before the unit is imported,
# so os.getenv, os.getenvb, and any alias the unit binds at import (such as `from os import environb`) are guarded.
original = os.environ
os.environ = Environ(original)
original_bytes = os.environb if os.supports_bytes_environ else None
if original_bytes is not None:
    os.environb = Environ(original_bytes)
import activity_tracker_portal.compose_heart_rate_range as module
import test_compose_heart_rate_range_1 as t
# The daily summaries are built through the published derive unit and summary-contract@1 before the calls begin.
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
        specs = [
            DaySpec(date(2026, 11, 22), publication=("superseded", "conflicted")),
            DaySpec(
                date(2026, 11, 24),
                "partial",
                (3, 200, 60, 80, 1, 2),
                publication=("refresh-failed",),
            ),
            DaySpec(date(2026, 11, 25), "failed"),
        ]
        given_conditions = [["superseded", "conflicted", "superseded"], ["refresh-failed"], []]
        days = [
            make_day(spec, conditions)
            for spec, conditions in zip(specs, given_conditions, strict=True)
        ]
        given = list(days)

        def snapshot():
            return (
                [id(day) for day in given],
                [
                    (id(day.publication_conditions), list(day.publication_conditions))
                    for day in given
                ],
                [(id(day.summary), day.summary.header, day.summary.body_bytes) for day in given],
            )

        before = snapshot()
        result = compose(WEEK, given)
        self.assertEqual(snapshot(), before)
        self.assertEqual(result, expected_range(WEEK, specs, given_conditions))
        # Refusals leave the input unchanged too.
        given.append(
            forged(make_day(DaySpec(TODAY)), derivation_version="derive-heart-rate-summary@2")
        )
        before = snapshot()
        self.refused(UNSUPPORTED, WEEK, given)
        self.assertEqual(snapshot(), before)
        given[-1] = with_body(make_day(DaySpec(TODAY)), b"{}")
        before = snapshot()
        self.refused(INVALID, WEEK, given)
        self.assertEqual(snapshot(), before)

    def test_values_are_frozen(self) -> None:
        population = SamplePopulation(2, 150, Fraction(75), 70, 80, 0, 0)
        entry = HeartRateDay(TODAY, "measured", (), (), population)
        result = HeartRateRange(
            V1,
            summarize_range(measure=HR_MEASURE, record_type=HR_RECORD_TYPE, period=WEEK, days=()),
            (entry,),
            population,
        )
        expected_fields: dict[type, list[str]] = {
            SamplePopulation: POPULATION_FIELDS,
            HeartRateDay: DAY_FIELDS,
            HeartRateRange: RANGE_FIELDS,
        }
        for value in (population, entry, result):
            with self.subTest(type(value).__name__):
                self.assertTrue(dataclasses.is_dataclass(value))
                self.assertTrue(type(value).__dataclass_params__.frozen)
                names = [item.name for item in dataclasses.fields(value)]
                self.assertEqual(names, expected_fields[type(value)])
                for name in names:
                    with self.assertRaises(dataclasses.FrozenInstanceError):
                        setattr(value, name, None)
                # Every field is required, and the values do not check their fields: the operation does.
                with self.assertRaises(TypeError):
                    type(value)()  # ty: ignore[missing-argument] - the missing arguments are the case
                odd = type(value)(*([None] * len(names)))  # ty: ignore[invalid-argument-type] - unchecked values
                self.assertEqual([getattr(odd, name) for name in names], [None] * len(names))
        self.assertTrue(issubclass(HeartRateRangeFailure, Exception))
        failure = HeartRateRangeFailure(INVALID)
        self.assertEqual(
            (failure.args, failure.failure, vars(failure)),
            ((INVALID,), INVALID, {"failure": INVALID}),
        )


# ---- R3 ----


class R3Constants(unittest.TestCase):
    def test_constants_are_exact(self) -> None:
        self.assertEqual(COMPOSITION_VERSION, "compose-heart-rate-range@1")
        self.assertEqual((MEASURE, RECORD_TYPE), ("heart-rate-summary", "heart-rate"))
        self.assertEqual(SUPPORTED_DERIVATION_VERSIONS, ("derive-heart-rate-summary@1",))
        self.assertEqual(FAILURES, (INVALID, UNSUPPORTED, VIOLATED))
        self.assertEqual(list(FAILURES), [item["name"] for item in CONTRACT["named_failures"]])
        for vocabulary in (SUPPORTED_DERIVATION_VERSIONS, FAILURES):
            self.assertIs(type(vocabulary), tuple)
        for name in (
            (COMPOSITION_VERSION, MEASURE, RECORD_TYPE) + SUPPORTED_DERIVATION_VERSIONS + FAILURES
        ):
            self.assertIs(type(name), str)
        for name in FAILURES:
            self.assertRegex(name, r"^[a-z0-9]+(-[a-z0-9]+)*$")

    def test_measure_and_versions_are_the_derive_units(self) -> None:
        self.assertIs(MEASURE, derive_heart_rate_summary.MEASURE)
        self.assertIs(RECORD_TYPE, derive_heart_rate_summary.RECORD_TYPE)
        self.assertIn(RECORD_TYPE, summary_contract.MEASURES[MEASURE])
        self.assertEqual(
            SUPPORTED_DERIVATION_VERSIONS, (derive_heart_rate_summary.DERIVATION_VERSION,)
        )
        self.assertEqual(derive_heart_rate_summary.DERIVATION_VERSION, DERIVE_V1)


# ---- R4 ----


class R4SharedResultAndArguments(Checks):
    def test_range_summary_is_the_shared_result_unchanged(self) -> None:
        rng = random.Random(SEED + 1)
        for _number, period in enumerate(
            (
                WEEK,
                range_summary_contract.preset_period(30, TODAY),
                range_summary_contract.last_year_period(date(2028, 3, 1)),
            )
        ):
            with self.subTest(period=period.kind):
                specs = random_specs(rng, model_dates(period.first_date, period.last_date), 0.6)
                days = [make_day(spec, list(spec.publication) * 2) for spec in specs]
                result = self.composed(period, specs, days=days)
                direct = summarize_range(
                    measure=HR_MEASURE,
                    record_type=HR_RECORD_TYPE,
                    period=period,
                    days=[make_day(spec) for spec in specs],
                )
                self.assertEqual(result.range_summary, direct)
                for item in dataclasses.fields(RangeSummary):
                    self.assertIs(
                        type(getattr(result.range_summary, item.name)),
                        type(getattr(direct, item.name)),
                        item.name,
                    )
        # The call is made once, through the module, with the Heart Rate key, the period, and the checked days, each
        # with its publication conditions copied to a tuple; the result holds the very object it returns (settles).
        specs = [
            DaySpec(date(2026, 11, 22), publication=("superseded",)),
            DaySpec(date(2026, 11, 24), "missing"),
            DaySpec(
                TODAY,
                "partial",
                (1, 90, 90, 90, 0, 0),
                publication=("conflicted", "refresh-failed"),
            ),
        ]
        given = [["superseded", "superseded"], (), {"refresh-failed", "conflicted"}]
        days = [make_day(spec, conditions) for spec, conditions in zip(specs, given, strict=True)]
        seen = []

        def spy(original, args, kwargs):
            passed = list(kwargs["days"])
            returned = original(*args, **dict(kwargs, days=passed))
            seen.append((args, kwargs, passed, returned))
            return returned

        with summarize_stand_in(spy) as calls:
            result = compose(WEEK, iter(days))
        self.assertEqual(calls, [("days", "measure", "period", "record_type", 0)])
        args, kwargs, passed, returned = seen[0]
        self.assertIs(kwargs["measure"], MEASURE)
        self.assertIs(kwargs["record_type"], RECORD_TYPE)
        self.assertEqual(kwargs["period"], WEEK)
        self.assertEqual(len(passed), 3)
        for day, original_day, conditions in zip(passed, days, given, strict=True):
            self.assertIs(type(day), RangeDay)
            self.assertEqual(day.summary, original_day.summary)
            self.assertIs(type(day.publication_conditions), tuple)
            self.assertEqual(sorted(day.publication_conditions), sorted(conditions))
        self.assertIs(result.range_summary, returned)
        self.assertEqual(result, expected_range(WEEK, specs, given))

    def test_days_may_be_any_iterable_read_once(self) -> None:
        specs = [
            DaySpec(date(2026, 11, 22)),
            DaySpec(date(2026, 11, 23), "partial", (4, 300, 60, 90, 1, 2)),
            DaySpec(
                date(2026, 11, 26), "unresolved", conditions=frozenset({"equal-time-conflict"})
            ),
        ]
        days = [make_day(spec) for spec in specs]

        class ReadOnce:
            def __init__(self, items):
                self.items, self.reads = list(items), 0

            def __iter__(self):
                self.reads += 1
                if self.reads > 1:
                    raise AssertionError("read twice")
                return iter(self.items)

        # The plain list composes first, outside any subtest.
        self.composed(WEEK, specs, days=days)
        once = ReadOnce(days)
        for variant in (
            days,
            tuple(days),
            iter(days),
            (day for day in days),
            map(lambda day: day, days),
            collections.deque(days),
            {index: day for index, day in enumerate(days)}.values(),
            once,
        ):
            with self.subTest(variant=type(variant).__name__):
                self.composed(WEEK, specs, days=variant)
        self.assertEqual(once.reads, 1)
        one = [specs[1]]
        for variant in ({make_day(one[0])}, frozenset({make_day(one[0])})):
            with self.subTest(variant=type(variant).__name__):
                self.composed(WEEK, one, days=variant)
        for variant in ((), [], iter(()), set(), frozenset(), (day for day in ())):
            with self.subTest(empty=type(variant).__name__):
                result = self.composed(WEEK, [], days=variant)
                self.assertEqual((result.days, result.population), ((), None))

    def test_disallowed_days_containers_are_refused(self) -> None:
        day = make_day(DaySpec(date(2026, 11, 23)))
        reads = []

        class RecordingMapping(collections.abc.Mapping):
            def __init__(self, entries):
                self.entries = entries

            def __getitem__(self, key):
                reads.append("getitem")
                return self.entries[key]

            def __iter__(self):
                reads.append("iter")
                return iter(self.entries)

            def __len__(self):
                reads.append("len")
                return len(self.entries)

        def recording(base):
            return type(
                "Recording" + base.__name__,
                (base,),
                {
                    "__iter__": lambda self: reads.append("iter") or iter(()),
                    "__len__": lambda self: reads.append("len") or 0,
                    "__bool__": lambda self: reads.append("bool") or False,
                },
            )

        class IterableRangeDay(RangeDay):
            def __iter__(self):
                reads.append("iter")
                return iter([day])

        containers = [
            "",
            "conflicted",
            b"",
            b"x",
            bytearray(),
            bytearray(b"x"),
            {},
            {date(2026, 11, 23): day},
            {"day": day},
            types.MappingProxyType({}),
            collections.OrderedDict(),
            collections.UserDict(),
            RecordingMapping({}),
            RecordingMapping({0: day}),
            None,
            day,
            recording(str)("x"),
            recording(bytes)(b"x"),
            recording(bytearray)(b"x"),
            IterableRangeDay(day.summary, ()),
            5,
            1.5,
            object(),
        ]
        for days in containers:
            with self.subTest(days=type(days).__name__):
                self.refused(INVALID, WEEK, days)
        # Refused before iterating: neither the mapping nor the subclasses were read.
        self.assertEqual(reads, [])

    def test_publication_condition_containers_are_checked(self) -> None:
        spec = DaySpec(date(2026, 11, 23))
        summary = build_day_summary(spec)
        accepted = (
            ["conflicted"],
            ("superseded", "conflicted"),
            {"refresh-failed"},
            frozenset(PUBLICATION_NAMES),
            ["superseded", "superseded", "conflicted"],
            [],
            (),
            set(),
            frozenset(),
            list(reversed(PUBLICATION_NAMES)) * 2,
        )
        for conditions in accepted:
            with self.subTest(conditions=repr(conditions)):
                result = self.composed(
                    WEEK, [spec], days=[RangeDay(summary, conditions)], publications=[conditions]
                )
                self.assertEqual(
                    result.days[0].publication_conditions, ordered_conditions(conditions)
                )
        reads = []

        def subclass(base):
            return type(
                "Caller" + base.__name__,
                (base,),
                {"__iter__": lambda self: reads.append("iter") or iter(())},
            )

        refused = [
            "conflicted",
            "",
            b"conflicted",
            None,
            5,
            {"conflicted": 1},
            {"conflicted": 1}.keys(),
            (name for name in ["conflicted"]),
            iter(["conflicted"]),
            collections.deque(["conflicted"]),
            subclass(list)(["conflicted"]),
            subclass(tuple)(["conflicted"]),
            subclass(set)(["conflicted"]),
            subclass(frozenset)(["conflicted"]),
            [NamedFailure("conflicted")],
            [b"conflicted"],
            [None],
            [5],
            ("conflicted", 5),
            [("conflicted",)],
            ["source-conflict"],
            ["measured"],
            ["Conflicted"],
            ["conflicted "],
            [INVALID],
            [MARKER_TEXT],
        ]
        for conditions in refused:
            with self.subTest(conditions=type(conditions).__name__):
                self.refused(INVALID, WEEK, [RangeDay(summary, conditions)])  # ty: ignore[invalid-argument-type] - wrong type on purpose
        self.assertEqual(reads, [])

    def test_days_the_range_contract_refuses_are_input_invalid(self) -> None:
        first, second = (
            make_day(DaySpec(date(2026, 11, 23))),
            make_day(DaySpec(date(2026, 11, 24), "missing")),
        )
        third = make_day(DaySpec(date(2026, 11, 25), "partial"))
        steps = forged(
            first, measure="daily-steps", record_type="steps", processor_version="interpret-steps@1"
        )
        cases = [
            ("other measure", WEEK, [steps]),
            ("forged record type", WEEK, [forged(first, record_type="steps")]),
            ("forged measure", WEEK, [forged(first, measure="daily-steps")]),
            (
                "future summary contract",
                WEEK,
                [forged(first, contract_version="summary-contract@2")],
            ),
            ("unknown primary state", WEEK, [forged(first, primary_state="bogus")]),
            ("unknown evidence condition", WEEK, [forged(second, evidence_conditions=("bogus",))]),
            (
                "date after the period",
                custom(date(2026, 11, 22), date(2026, 11, 24)),
                [first, third],
            ),
            ("date before the period", custom(date(2026, 11, 24), TODAY), [first]),
            ("out of order", WEEK, [second, first]),
            ("out of order later", WEEK, [first, third, second]),
            ("repeated", WEEK, [first, first]),
            (
                "repeated date with other states",
                WEEK,
                [first, make_day(DaySpec(date(2026, 11, 23), "missing"))],
            ),
            ("unknown publication condition", WEEK, [RangeDay(first.summary, ["source-conflict"])]),
            (
                "inconsistent period",
                RangePeriod("last-7-dates", date(2026, 11, 23), TODAY),
                [first],
            ),
            ("reversed period", custom(TODAY, date(2026, 11, 22)), []),
            ("unknown period kind", RangePeriod("last-14-dates", date(2026, 11, 15), TODAY), []),
            ("period longer than a year", custom(date(2025, 11, 27), TODAY), []),
            (
                "period of datetimes",
                RangePeriod("custom", datetime(2026, 11, 22), datetime(2026, 11, 28)),
                [],
            ),
            ("period as a tuple", ("custom", date(2026, 11, 22), TODAY), []),
            ("period as None", None, []),
            (
                "period duck-typed",
                types.SimpleNamespace(
                    kind="custom", first_date=date(2026, 11, 22), last_date=TODAY
                ),
                [],
            ),
            ("summary instead of a day", WEEK, [first.summary]),
            ("pair instead of a day", WEEK, [(first.summary, ())]),
            ("header instead of a summary", WEEK, [RangeDay(first.summary.header, ())]),  # ty: ignore[invalid-argument-type] - on purpose
            ("None among the days", WEEK, [first, None]),
        ]
        for label, period, days in cases:
            with self.subTest(label):
                self.refused(INVALID, period, days)
        # The real range contract refuses them, and the unit never lets its failure through.
        with self.assertRaises(RangeSummaryFailure):
            summarize_range(
                measure=HR_MEASURE, record_type=HR_RECORD_TYPE, period=WEEK, days=[second, first]
            )


# ---- R5 ----


class R5DerivationVersions(Checks):
    def test_unsupported_derivation_version_is_refused(self) -> None:
        good = make_day(DaySpec(date(2026, 11, 23)))
        later = make_day(DaySpec(date(2026, 11, 26), "partial", (3, 200, 60, 80, 0, 0)))
        built = make_day(DaySpec(date(2026, 11, 25), derivation="derive-heart-rate-summary@2"))
        self.assertEqual(built.summary.header.derivation_version, "derive-heart-rate-summary@2")
        for version in (
            "derive-heart-rate-summary@2",
            "derive-heart-rate-summary@10",
            "derive-daily-steps@1",
            "derive-heart-rate-summary@0",
            "Derive-heart-rate-summary@1",
            "derive-heart-rate-summary@1 ",
            "derive-heart-rate-summary",
            "",
            MARKER_DERIVATION,
        ):
            unsupported = forged(make_day(DaySpec(date(2026, 11, 25))), derivation_version=version)
            for days in (
                [unsupported],
                [good, unsupported],
                [unsupported, later],
                [good, unsupported, later],
            ):
                with self.subTest(version=version, days=len(days)):
                    self.refused(UNSUPPORTED, WEEK, days)
        self.refused(UNSUPPORTED, WEEK, [good, built, later])
        # The supported version composes, whatever the processor version (R5: processors are not checked).
        specs = [
            DaySpec(date(2026, 11, 23), processor="interpret-heart-rate@2"),
            DaySpec(date(2026, 11, 25), processor="interpret-heart-rate@7"),
            DaySpec(TODAY),
        ]
        self.composed(WEEK, specs)

    def test_unsupported_version_without_a_value_is_refused(self) -> None:
        good = make_day(DaySpec(date(2026, 11, 23)))
        for state in NO_VALUE_STATES:
            with self.subTest(state=state):
                built = make_day(
                    DaySpec(date(2026, 11, 24), state, derivation="derive-heart-rate-summary@2")
                )
                self.refused(UNSUPPORTED, WEEK, [built])
                self.refused(UNSUPPORTED, WEEK, [good, built])
                forged_day = forged(
                    make_day(DaySpec(date(2026, 11, 24), state)), derivation_version=""
                )
                self.refused(UNSUPPORTED, WEEK, [forged_day, make_day(DaySpec(TODAY, "missing"))])

    def test_versions_are_checked_before_any_body_is_read(self) -> None:
        good = make_day(DaySpec(date(2026, 11, 23)))
        unsupported = forged(
            make_day(DaySpec(date(2026, 11, 25))), derivation_version="derive-heart-rate-summary@2"
        )
        unsupported_missing = make_day(
            DaySpec(date(2026, 11, 25), "missing", derivation="derive-heart-rate-summary@2")
        )
        body_faults = [
            with_body(good, b"\xff" + body_of(1, 70, 70, 70)),
            with_body(good, body_of(1, 70, 60, 80)),
            with_body(good, body_of(1, 70, 70, 70).replace(b",", b", ")),
            forged(good, digest=sha(b"other")),
            forged(good, body=None, digest=None),
            with_body(make_day(DaySpec(date(2026, 11, 23), "failed")), body_of(1, 70, 70, 70)),
            forged(make_day(DaySpec(date(2026, 11, 23), "missing")), digest=sha(b"")),
        ]
        later = make_day(DaySpec(TODAY))
        for number, fault in enumerate(body_faults):
            for other in (unsupported, unsupported_missing):
                with self.subTest(fault=number, other=other.summary.header.primary_state):
                    self.refused(INVALID, WEEK, [fault, later])
                    self.refused(UNSUPPORTED, WEEK, [fault, other])
                    self.refused(UNSUPPORTED, WEEK, [fault, other, later])
        # The unsupported day's own body is never read either.
        for raw in (b"\xff", body_of(1, 70, 60, 80), b"", b"[]"):
            with self.subTest(own_body=raw):
                self.refused(UNSUPPORTED, WEEK, [with_body(unsupported, raw)])
                self.refused(UNSUPPORTED, WEEK, [forged(unsupported, digest=sha(b"other"))])
        self.refused(
            UNSUPPORTED, WEEK, [good, with_body(unsupported_missing, body_of(1, 70, 70, 70))]
        )


# ---- R6 ----


class R6BodiesAndDigests(Checks):
    def test_body_is_read_exactly(self) -> None:
        figures_cases = [
            (1, 1, 1, 1, 0, 0),
            (1, 300, 300, 300, 1, 2),
            (2, 301, 1, 300, 0, 0),
            (3, 200, 60, 80, 0, 0),
            (3, 220, 60, 80, 3, 6),
            (7, 7, 1, 1, 7, 15),
            (5, 1500, 300, 300, 2, 4),
            (1000, 120000, 60, 180, 1, 999),
            (LIMIT, LIMIT, 1, 1, LIMIT // 2, LIMIT),
            (2**51, 3 * 2**51, 3, 3, 1, LIMIT),
            ((LIMIT - 301) // 300 + 2, 301 + ((LIMIT - 301) // 300) * 300, 1, 300, 0, 0),
        ]
        for figures in figures_cases:
            self.assertTrue(attainable(figures), figures)
            with self.subTest(figures=figures):
                spec = DaySpec(date(2026, 11, 24), "measured", figures)
                result = self.composed(WEEK, [spec])
                population = result.days[0].population
                self.assertEqual(
                    [getattr(population, name) for name in POPULATION_FIELDS],
                    [
                        figures[0],
                        figures[1],
                        Fraction(figures[1], figures[0]),
                        figures[2],
                        figures[3],
                        figures[4],
                        figures[5],
                    ],
                )
                self.assertEqual(result.population, population)
        # The reader is the unit's own (R6): its source reaches no private name of another package module. The checker
        # refuses every forbidden form below and allows the public ones, so a gap in it cannot pass silently.
        for source in PRIVATE_ACCESS_SOURCES:
            with self.subTest(refused_source=source):
                self.assertTrue(private_package_accesses(source), source)
        for source in PUBLIC_ACCESS_SOURCES:
            with self.subTest(allowed_source=source):
                self.assertEqual(private_package_accesses(source), [], source)
        # A name bound to a module somewhere and to something else elsewhere is uncertain: the check says nothing about
        # it and reports it for implementation review, as it does a non-literal import anchor (Residuals).
        self.assertEqual(uncertain_package_names(PUBLIC_ACCESS_SOURCES[-1]), ["reader"])
        for source, uncertain in DEFERRED_SOURCES:
            with self.subTest(deferred_source=source):
                self.assertEqual(private_package_accesses(source), [], source)
                self.assertEqual(uncertain_package_names(source), uncertain, source)
        # Bindings are collected exactly as Python makes them: each binding form makes the alias uncertain, and a
        # target that binds no name leaves it certain.
        for form in BINDING_FORMS:
            source = f"from . import summary_contract\n{form}\nsummary_contract._encode"
            with self.subTest(binding_form=form):
                self.assertEqual(private_package_accesses(source), [], source)
                self.assertEqual(uncertain_package_names(source), ["summary_contract"], source)
        for form in NON_BINDING_FORMS:
            source = f"from . import summary_contract\n{form}\nsummary_contract._encode"
            with self.subTest(non_binding_form=form):
                self.assertTrue(private_package_accesses(source), source)
        self.assertEqual(private_package_accesses(UNIT_SOURCE.read_text(encoding="utf-8")), [])

    def test_real_derived_bodies_are_accepted(self) -> None:
        names = list(DERIVED_WINDOWS)
        first = date(2026, 1, 1)
        period = custom(first, first + (len(names) - 1) * DAY)
        days = []
        for offset, name in enumerate(names):
            series, _, state, conditions, figures = DERIVED_WINDOWS[name]
            day = first + offset * DAY
            summary = derived_summary(day, name)
            # The window gives the summary this file expects, and its body holds the figures written here.
            self.assertEqual(
                (summary.header.primary_state, summary.header.evidence_conditions),
                (state, conditions),
                name,
            )
            self.assertEqual(figures_in(summary), figures, name)
            if figures is not None:
                self.assertEqual(summary.body_bytes, body_of(*figures), name)
            days.append(RangeDay(summary, ()))
            with self.subTest(window=name):
                alone = compose(custom(day, day), [days[-1]])
                self.assert_types(alone)
                self.assertEqual(alone.days, (expected_entry(day, state, conditions, (), figures),))
                self.assertEqual(alone.population, population_of([figures]))
        result = compose(period, days)
        self.assert_types(result)
        self.assertEqual(
            result.range_summary,
            summarize_range(
                measure=HR_MEASURE, record_type=HR_RECORD_TYPE, period=period, days=days
            ),
        )
        expected = tuple(
            expected_entry(
                first + offset * DAY,
                DERIVED_WINDOWS[name][2],
                DERIVED_WINDOWS[name][3],
                (),
                DERIVED_WINDOWS[name][4],
            )
            for offset, name in enumerate(names)
        )
        self.assertEqual(result.days, expected)
        self.assertEqual(
            result.population, population_of([DERIVED_WINDOWS[name][4] for name in names])
        )
        # Worked by hand from the windows' figures: 41 samples summing to 3735 bpm, 3 groups of 7 members.
        self.assertEqual(
            result.population, SamplePopulation(41, 3735, Fraction(3735, 41), 1, 300, 3, 7)
        )

    def test_noncanonical_bodies_are_refused(self) -> None:
        canonical = body_of(3, 200, 60, 80, 1, 2)
        text = canonical.decode()
        reordered = (
            '{"duplicate_groups":1,"duplicate_group_members":2,"maximum_beats_per_minute":80,'
            '"minimum_beats_per_minute":60,"sample_count":3,"sum_beats_per_minute":200}'
        )
        bodies = [
            reordered,
            text.replace(":", ": "),
            text.replace(",", ", "),
            " " + text,
            text + "\n",
            text + " ",
            "\t" + text,
            text.replace('"duplicate_groups":1', '"duplicate_groups":1.0'),
            text.replace('"duplicate_groups":1', '"duplicate_groups":1e0'),
            text.replace('"sum_beats_per_minute":200', '"sum_beats_per_minute":2e2'),
            text.replace('"sum_beats_per_minute":200', '"sum_beats_per_minute":2E2'),
            text.replace('"sum_beats_per_minute":200', '"sum_beats_per_minute":200.0'),
            body_of(3, 200, 60, 80, 0, 0)
            .decode()
            .replace('"duplicate_groups":0', '"duplicate_groups":-0'),
            body_of(3, 200, 60, 80, 0, 0)
            .decode()
            .replace('"duplicate_group_members":0', '"duplicate_group_members":-0'),
            text.replace('"sample_count":3', '"sample_count":03'),
            text.replace('"sample_count":3', '"sample_count":+3'),
            text.replace('"sample_count"', '"sample\\u005fcount"'),
            text.replace('"sample_count"', '"\\u0073ample_count"'),
            text.replace('"sample_count":3', '"sample_count":"3"'),
            text.replace('"sample_count":3', '"sample_count":true'),
            text.replace('"duplicate_group_members":2', '"duplicate_group_members":null'),
            text.replace('"sample_count":3', '"sample_count":[3]'),
            text.replace('"sample_count":3', '"sample_count":{"value":3}'),
            text.replace('"sum_beats_per_minute":200', '"sum_beats_per_minute":200,"zz":0'),
            text.replace('"duplicate_group_members":2,', ""),
            text.replace("{", '{"a":1,'),
            text.replace(
                '"duplicate_group_members":2',
                '"duplicate_group_members":2,"duplicate_group_members":2',
            ),
            "﻿" + text,
            "[" + text + "]",
            '"' + text.replace('"', '\\"') + '"',
            "3",
            "null",
            "{}",
            text.replace('"sample_count":3', '"sample_count":-3'),
            text.replace('"sum_beats_per_minute":200', f'"sum_beats_per_minute":{2**53}'),
            text.replace('"sample_count":3', f'"sample_count":{2**53}'),
        ]
        for raw in bodies:
            encoded = raw.encode("utf-8") if isinstance(raw, str) else raw
            with self.subTest(body=raw[:120]):
                day = with_body(
                    make_day(DaySpec(date(2026, 11, 24), "measured", (3, 200, 60, 80, 1, 2))),
                    encoded,
                )
                self.refused(INVALID, WEEK, [make_day(DaySpec(date(2026, 11, 22))), day])
        # Values outside the integer domain whose bodies break no other rule: above 2^53 - 1, and JSON booleans,
        # which a reader that accepts bool as int would take for 1 and 0.
        domain = [
            body_of(2**53, 2**53, 1, 1, 0, 0),
            body_of(3, 200, 60, 80, 1, 2**53),
            body_of(1, 70, 70, 70, 1, 2**64),
            body_of(3, 200, 60, 80, 0, 0).replace(
                b'"duplicate_group_members":0,"duplicate_groups":0',
                b'"duplicate_group_members":false,"duplicate_groups":false',
            ),
            body_of(1, 70, 70, 70, 0, 0).replace(b'"sample_count":1', b'"sample_count":true'),
            body_of(1, 1, 1, 1, 0, 0).replace(
                b'"maximum_beats_per_minute":1,"minimum_beats_per_minute":1,'
                b'"sample_count":1,"sum_beats_per_minute":1',
                b'"maximum_beats_per_minute":true,"minimum_beats_per_minute":true,'
                b'"sample_count":true,"sum_beats_per_minute":true',
            ),
        ]
        for raw in domain:
            with self.subTest(domain=raw[:120]):
                day = with_body(
                    make_day(DaySpec(date(2026, 11, 24), "measured", (3, 200, 60, 80, 1, 2))), raw
                )
                self.refused(INVALID, WEEK, [day])
        # The largest value is inside.
        self.composed(WEEK, [DaySpec(date(2026, 11, 24), "measured", (3, 200, 60, 80, 1, LIMIT))])
        # The canonical spelling of the same figures composes.
        self.composed(WEEK, [DaySpec(date(2026, 11, 24), "measured", (3, 200, 60, 80, 1, 2))])

    def test_body_faults_are_this_units_refusals(self) -> None:
        text = body_of(3, 200, 60, 80, 1, 2)
        bodies = [
            b"\xff" + text,
            text[:-1] + b"\xff}",
            b"\xc0\xaf",
            text.decode().encode("utf-16"),
            b"\xed\xa0\x80",
            text[:-1],
            text[:20],
            b"",
            b"{",
            b"}",
            text.replace(b"200", b"NaN"),
            text.replace(b"200", b"Infinity"),
            text.replace(b"200", b"-Infinity"),
            text.replace(b'"sample_count":3', b'"sample_count":3,"sample_count":3'),
            text.replace(b"200", b"9" * 5000),
            text.replace(b"200", b"1" + b"0" * 4400),
            text.replace(b"200", b"2" + b"0" * 400 + b".0"),
            text.replace(b"200", b"1e400"),
            text.replace(b"200", b"[" * 100000 + b"]" * 100000),
            text.replace(b'"sample_count"', b'"\\ud800"'),
            b"\x00" + text,
        ]
        for raw in bodies:
            with self.subTest(body=raw[:60]):
                day = with_body(make_day(DaySpec(date(2026, 11, 24))), raw)
                self.refused(INVALID, WEEK, [day])
                self.refused(
                    INVALID,
                    WEEK,
                    [
                        make_day(DaySpec(date(2026, 11, 22), "missing")),
                        day,
                        make_day(DaySpec(TODAY)),
                    ],
                )

    def test_body_digest_must_match_the_header(self) -> None:
        day = make_day(DaySpec(date(2026, 11, 24), "partial", (2, 140, 60, 80, 0, 0)))
        body = cast(bytes, day.summary.body_bytes)
        self.assertEqual(day.summary.header.body_sha256, sha(body))
        for digest in (
            sha(b"other"),
            sha(body + b" "),
            sha(body).upper(),
            " " + sha(body),
            sha(body) + "\n",
            sha(body)[:-1],
            hashlib.sha1(body).hexdigest(),
            hashlib.sha256(body).digest().hex()[::-1],
            "",
            None,
        ):
            with self.subTest(digest=repr(digest)):
                self.refused(INVALID, WEEK, [forged(day, digest=digest)])
                self.refused(
                    INVALID,
                    WEEK,
                    [make_day(DaySpec(date(2026, 11, 22))), forged(day, digest=digest)],
                )
        # Bytes swapped for another valid body under the first digest.
        self.refused(INVALID, WEEK, [forged(day, body=body_of(2, 141, 60, 81, 0, 0))])
        self.composed(WEEK, [DaySpec(date(2026, 11, 24), "partial", (2, 140, 60, 80, 0, 0))])

    def test_days_without_a_value_carry_no_body_or_digest(self) -> None:
        stray = body_of(1, 70, 70, 70)
        for state in NO_VALUE_STATES:
            day = make_day(DaySpec(date(2026, 11, 24), state))
            self.assertIsNone(day.summary.body_bytes)
            self.assertIsNone(day.summary.header.body_sha256)
            for label, bad in (
                ("body and digest", with_body(day, stray)),
                ("digest only", forged(day, digest=sha(b""))),
                ("digest of the stray body", forged(day, digest=sha(stray))),
                ("body only", forged(day, body=stray)),
                ("empty body", with_body(day, b"")),
            ):
                with self.subTest(state=state, fault=label):
                    self.refused(INVALID, WEEK, [bad])
                    self.refused(INVALID, WEEK, [make_day(DaySpec(date(2026, 11, 23))), bad])
            self.composed(WEEK, [DaySpec(date(2026, 11, 24), state)])

    def test_valued_day_without_a_body_is_refused(self) -> None:
        for state in VALUED_STATES:
            day = make_day(DaySpec(date(2026, 11, 24), state))
            for label, bad in (
                ("neither", forged(day, body=None, digest=None)),
                ("digest only", forged(day, body=None)),
                ("body only", forged(day, digest=None)),
            ):
                with self.subTest(state=state, fault=label):
                    self.refused(INVALID, WEEK, [bad])
                    self.refused(INVALID, WEEK, [bad, make_day(DaySpec(TODAY, "missing"))])

    def test_values_outside_1_to_300_are_refused(self) -> None:
        for figures in (
            (1, 0, 0, 0, 0, 0),
            (1, 301, 301, 301, 0, 0),
            (2, 300, 0, 300, 0, 0),
            (2, 302, 1, 301, 0, 0),
            (2, 601, 300, 301, 0, 0),
            (3, 1000, 1, 1000, 0, 0),
            (2, 1, 0, 1, 0, 0),
            (2, 602, 301, 301, 0, 0),
        ):
            with self.subTest(figures=figures):
                spec_day = make_day(DaySpec(date(2026, 11, 24)))
                self.refused(INVALID, WEEK, [with_body(spec_day, body_of(*figures))])
        # Both ends are inside.
        self.composed(
            WEEK,
            [
                DaySpec(date(2026, 11, 23), "measured", (1, 1, 1, 1, 0, 0)),
                DaySpec(date(2026, 11, 24), "measured", (1, 300, 300, 300, 0, 0)),
                DaySpec(date(2026, 11, 25), "partial", (2, 301, 1, 300, 0, 0)),
            ],
        )

    def test_unattainable_extrema_and_sums_are_refused(self) -> None:
        refused = [
            (
                1,
                70,
                60,
                80,
                0,
                0,
            ),  # Astra's one-sample body: inside count x minimum and count x maximum.
            (1, 71, 70, 70, 0, 0),
            (1, 69, 70, 70, 0, 0),
            (1, 70, 70, 71, 0, 0),
            (2, 119, 60, 80, 0, 0),
            (2, 161, 60, 80, 0, 0),
            (2, 139, 60, 80, 0, 0),
            (2, 141, 60, 80, 0, 0),
            (3, 181, 60, 80, 0, 0),
            (3, 199, 60, 80, 0, 0),
            (3, 221, 60, 80, 0, 0),
            (3, 239, 60, 80, 0, 0),
            (2, 140, 80, 60, 0, 0),
            (3, 200, 80, 60, 0, 0),
            (0, 0, 60, 80, 0, 0),
            (0, 70, 70, 70, 0, 0),
            (10, 10 * 60 + 19, 60, 80, 0, 0),
            (10, 10 * 80 - 19, 60, 80, 0, 0),
        ]
        for figures in refused:
            self.assertFalse(attainable(figures), figures)
            with self.subTest(figures=figures):
                self.refused(
                    INVALID,
                    WEEK,
                    [with_body(make_day(DaySpec(date(2026, 11, 24))), body_of(*figures))],
                )
        accepted = [
            (1, 70, 70, 70, 0, 0),
            (2, 140, 60, 80, 0, 0),
            (3, 200, 60, 80, 0, 0),
            (3, 220, 60, 80, 0, 0),
            (10, 60 + 80 + 8 * 60, 60, 80, 0, 0),
            (10, 60 + 80 + 8 * 80, 60, 80, 0, 0),
            (2, 140, 70, 70, 0, 0),
            (4, 280, 70, 70, 0, 0),
        ]
        for figures in accepted:
            with self.subTest(accepted=figures):
                self.composed(WEEK, [DaySpec(date(2026, 11, 24), "measured", figures)])

    def test_inconsistent_group_counts_are_refused(self) -> None:
        for figures in (
            (2, 140, 60, 80, 3, 6),
            (1, 70, 70, 70, 2, 4),
            (2, 140, 60, 80, 1, 1),
            (2, 140, 60, 80, 1, 0),
            (2, 140, 60, 80, 0, 2),
            (3, 200, 60, 80, 2, 3),
            (3, 200, 60, 80, 0, 1),
            (3, 200, 60, 80, 3, 5),
        ):
            self.assertFalse(attainable(figures), figures)
            with self.subTest(figures=figures):
                self.refused(
                    INVALID,
                    WEEK,
                    [with_body(make_day(DaySpec(date(2026, 11, 24))), body_of(*figures))],
                )
        for figures in (
            (2, 140, 60, 80, 1, 2),
            (2, 140, 60, 80, 2, 4),
            (2, 140, 60, 80, 1, 7),
            (3, 200, 60, 80, 3, 6),
            (1, 70, 70, 70, 1, 2),
            (3, 200, 60, 80, 1, 2**40),
        ):
            with self.subTest(accepted=figures):
                self.composed(WEEK, [DaySpec(date(2026, 11, 24), "measured", figures)])


# ---- R7 ----


class R7ContributingDays(Checks):
    def test_measured_and_partial_days_contribute(self) -> None:
        specs = [
            DaySpec(date(2026, 11, 22), "measured", (2, 120, 50, 70, 0, 0)),
            DaySpec(
                date(2026, 11, 23),
                "partial",
                (1, 90, 90, 90, 0, 0),
                frozenset({"equal-time-conflict", "source-conflict"}),
            ),
            DaySpec(
                date(2026, 11, 25),
                "partial",
                (3, 300, 80, 120, 1, 2),
                frozenset({"unallocatable-interval"}),
            ),
        ]
        result = self.composed(WEEK, specs)
        self.assertEqual(result.population, SamplePopulation(6, 510, Fraction(85), 50, 120, 1, 2))
        self.assertEqual([entry.population is None for entry in result.days], [False, False, False])
        only_partial = self.composed(WEEK, specs[1:])
        self.assertEqual(
            only_partial.population, SamplePopulation(4, 390, Fraction(390, 4), 80, 120, 1, 2)
        )

    def test_days_with_publication_conditions_contribute(self) -> None:
        for name in PUBLICATION_NAMES:
            with self.subTest(condition=name):
                specs = [
                    DaySpec(
                        date(2026, 11, 22), "measured", (2, 120, 50, 70, 0, 0), publication=(name,)
                    ),
                    DaySpec(
                        date(2026, 11, 23),
                        "partial",
                        (1, 90, 90, 90, 0, 0),
                        publication=(name, "superseded"),
                    ),
                ]
                result = self.composed(WEEK, specs)
                self.assertEqual(
                    result.population, SamplePopulation(3, 210, Fraction(70), 50, 90, 0, 0)
                )
                self.assertIs(result.range_summary.complete, False)
        everything = [
            DaySpec(
                day,
                "measured",
                (1, 60 + index, 60 + index, 60 + index, 0, 0),
                publication=PUBLICATION_NAMES,
            )
            for index, day in enumerate(week())
        ]
        self.assertEqual(populated(self.composed(WEEK, everything).population).sample_count, 7)

    def test_days_without_a_value_contribute_nothing(self) -> None:
        no_value = [
            DaySpec(day, state) for day, state in zip(week(), NO_VALUE_STATES, strict=False)
        ]
        result = self.composed(WEEK, no_value)
        self.assertIsNone(result.population)
        self.assertEqual([entry.population for entry in result.days], [None] * len(NO_VALUE_STATES))
        mixed = (
            no_value[:3]
            + [DaySpec(date(2026, 11, 25), "measured", (2, 400, 150, 250, 0, 0))]
            + no_value[4:]
        )
        result = self.composed(WEEK, mixed)
        # Nothing is read as zero: the minimum is the valued day's, and the count and sum are its alone.
        self.assertEqual(result.population, SamplePopulation(2, 400, Fraction(200), 150, 250, 0, 0))
        # Absent dates contribute nothing either.
        sparse = [DaySpec(TODAY, "partial", (1, 33, 33, 33, 0, 0))]
        result = self.composed(WEEK, sparse)
        self.assertEqual(
            (result.population, len(result.range_summary.absent_dates)),
            (SamplePopulation(1, 33, Fraction(33), 33, 33, 0, 0), 6),
        )

    def test_ties_and_withheld_records_change_nothing_at_range_level(self) -> None:
        first = date(2026, 2, 1)
        names = ("tie", "policy-excludes", "two-origins", "tie-only", "group", "one")
        days = [
            derived_day(first + offset * DAY, name, ("refresh-failed",) if name == "tie" else ())
            for offset, name in enumerate(names)
        ]
        period = custom(first, first + 6 * DAY)
        result = compose(period, days)
        self.assert_types(result)
        figures = [DERIVED_WINDOWS[name][4] for name in names]
        self.assertEqual(result.population, population_of(figures))
        self.assertEqual(
            [entry.primary_state for entry in result.days],
            ["partial", "measured", "unresolved", "unresolved", "measured", "measured"],
        )
        self.assertEqual(result.days[0].evidence_conditions, ("equal-time-conflict",))
        self.assertEqual(result.days[0].publication_conditions, ("refresh-failed",))
        self.assertEqual(result.days[2].evidence_conditions, ("selection-unresolved",))
        # The same figures in plain measured days give the same population: conditions and states add nothing.
        plain = [
            make_day(DaySpec(first + offset * DAY, "measured", item))
            for offset, item in enumerate(figures)
            if item is not None
        ]
        self.assertEqual(compose(period, plain).population, result.population)
        self.assertEqual(
            [entry.population for entry in compose(period, plain).days],
            [entry.population for entry in result.days if entry.population is not None],
        )


# ---- R8 ----


class R8RangePopulation(Checks):
    def test_population_is_exact_sum_count_min_max(self) -> None:
        specs = [
            DaySpec(date(2026, 11, 22), "measured", (4, 400, 70, 130, 0, 0)),
            DaySpec(date(2026, 11, 23), "missing"),
            DaySpec(date(2026, 11, 24), "partial", (2, 101, 1, 100, 0, 0)),
            DaySpec(date(2026, 11, 26), "measured", (3, 600, 150, 300, 0, 0)),
            DaySpec(TODAY, "measured", (1, 77, 77, 77, 0, 0)),
        ]
        result = self.composed(WEEK, specs)
        self.assertEqual(
            result.population, SamplePopulation(10, 1178, Fraction(1178, 10), 1, 300, 0, 0)
        )
        # The extrema come from different days than the counts.
        rng = random.Random(SEED + 2)
        for sample in range(20):
            with self.subTest(sample=sample):
                self.composed(WEEK, random_specs(rng, week(), 0.9))

    def test_mean_is_the_exact_fraction_of_sum_and_count(self) -> None:
        cases = [
            ((3, 200, 60, 80, 0, 0),),
            ((2, 140, 70, 70, 0, 0),),
            ((3, 200, 60, 80, 0, 0), (3, 202, 60, 80, 0, 0)),
            ((7, 500, 1, 300, 0, 0),),
            ((1, 1, 1, 1, 0, 0), (2, 3, 1, 2, 0, 0)),
            ((6, 400, 60, 80, 0, 0),),
        ]
        for figures_list in cases:
            with self.subTest(figures=figures_list):
                specs = [
                    DaySpec(date(2026, 11, 22) + index * DAY, "measured", figures)
                    for index, figures in enumerate(figures_list)
                ]
                result = self.composed(WEEK, specs)
                count = sum(item[0] for item in figures_list)
                total = sum(item[1] for item in figures_list)
                mean = populated(result.population).mean_beats_per_minute
                self.assertIs(type(mean), Fraction)
                self.assertEqual(mean, Fraction(total, count))
                self.assertEqual(mean * count, total)
        mean = populated(
            self.composed(
                WEEK, [DaySpec(date(2026, 11, 22), "measured", (3, 200, 60, 80, 0, 0))]
            ).population
        )
        self.assertEqual(
            (mean.mean_beats_per_minute.numerator, mean.mean_beats_per_minute.denominator), (200, 3)
        )
        whole = populated(
            self.composed(
                WEEK, [DaySpec(date(2026, 11, 22), "measured", (2, 140, 60, 80, 0, 0))]
            ).population
        )
        self.assertEqual(
            (whole.mean_beats_per_minute.numerator, whole.mean_beats_per_minute.denominator),
            (70, 1),
        )
        self.assertIs(type(whole.mean_beats_per_minute), Fraction)
        reduced = populated(
            self.composed(
                WEEK, [DaySpec(date(2026, 11, 22), "measured", (6, 400, 60, 80, 0, 0))]
            ).population
        )
        self.assertEqual(
            (reduced.mean_beats_per_minute.numerator, reduced.mean_beats_per_minute.denominator),
            (200, 3),
        )

    def test_daily_means_are_never_averaged(self) -> None:
        # The spec's example: 2 samples summing to 120, and 1 sample of 90. The range mean is 70, not 75.
        specs = [
            DaySpec(date(2026, 11, 22), "measured", (2, 120, 50, 70, 0, 0)),
            DaySpec(date(2026, 11, 23), "measured", (1, 90, 90, 90, 0, 0)),
        ]
        result = self.composed(WEEK, specs)
        self.assertEqual(populated(result.population).mean_beats_per_minute, Fraction(70))
        self.assertNotEqual(populated(result.population).mean_beats_per_minute, Fraction(75))
        # Far apart sample counts make the difference large.
        specs = [
            DaySpec(date(2026, 11, 22), "measured", (1000, 60000, 60, 60, 0, 0)),
            DaySpec(date(2026, 11, 23), "partial", (1, 200, 200, 200, 0, 0)),
        ]
        result = self.composed(WEEK, specs)
        self.assertEqual(populated(result.population).mean_beats_per_minute, Fraction(60200, 1001))
        # A derived day and a hand-written day combine the same way.
        derived = [
            derived_day(date(2026, 11, 22), "group"),
            make_day(DaySpec(date(2026, 11, 23), "measured", (1, 300, 300, 300, 0, 0))),
        ]
        result = compose(WEEK, derived)
        self.assertEqual(populated(result.population).mean_beats_per_minute, Fraction(242 + 300, 4))

    def test_duplicate_counts_are_summed(self) -> None:
        specs = [
            DaySpec(date(2026, 11, 22), "measured", (3, 200, 60, 80, 1, 2)),
            DaySpec(date(2026, 11, 23), "partial", (5, 400, 70, 90, 2, 7)),
            DaySpec(date(2026, 11, 24), "measured", (2, 140, 60, 80, 0, 0)),
            DaySpec(date(2026, 11, 25), "measured", (4, 300, 70, 80, 4, 8)),
        ]
        result = self.composed(WEEK, specs)
        self.assertEqual(
            (
                populated(result.population).duplicate_groups,
                populated(result.population).duplicate_group_members,
            ),
            (7, 17),
        )
        derived = [
            derived_day(date(2026, 11, 22), "group"),
            derived_day(date(2026, 11, 23), "inside"),
            derived_day(date(2026, 11, 24), "three-way"),
        ]
        result = compose(WEEK, derived)
        self.assertEqual(
            (
                populated(result.population).duplicate_groups,
                populated(result.population).duplicate_group_members,
            ),
            (3, 7),
        )

    def test_sums_beyond_2_53_stay_exact(self) -> None:
        big = (2**44 + 12345, 0, 299, 300, 2**43, 2**53 - 1)
        count = big[0]
        total = 299 + 300 + (count - 2) * 300 - 7
        big = (count, total, 299, 300, 2**43, 2**53 - 1)
        self.assertTrue(attainable(big))
        specs = [DaySpec(date(2026, 11, 22) + index * DAY, "measured", big) for index in range(3)]
        specs.append(DaySpec(TODAY, "partial", (3, 201, 1, 100, 1, 3)))
        result = self.composed(WEEK, specs)
        population = populated(result.population)
        self.assertEqual(population.sample_count, 3 * count + 3)
        self.assertEqual(population.sum_beats_per_minute, 3 * total + 201)
        self.assertGreater(population.sum_beats_per_minute, 2**53)
        self.assertNotEqual(float(population.sum_beats_per_minute), population.sum_beats_per_minute)
        self.assertEqual(population.duplicate_group_members, 3 * (2**53 - 1) + 3)
        self.assertEqual(population.mean_beats_per_minute, Fraction(3 * total + 201, 3 * count + 3))
        rng = random.Random(SEED + 3)
        for sample in range(6):
            with self.subTest(sample=sample):
                specs = random_specs(rng, week(), 1.0, big=0.8)
                self.composed(WEEK, specs)

    def test_no_population_without_a_valued_date(self) -> None:
        for specs in (
            [],
            [DaySpec(TODAY, "missing")],
            [DaySpec(day, "failed") for day in week()],
            [
                DaySpec(
                    date(2026, 11, 23),
                    "unresolved",
                    conditions=frozenset({"equal-time-conflict"}),
                    publication=("conflicted",),
                ),
                DaySpec(TODAY, "policy-pending"),
            ],
        ):
            with self.subTest(days=len(specs)):
                result = self.composed(WEEK, specs)
                self.assertIsNone(result.population)
                self.assertEqual(len(result.days), len(specs))
                self.assertEqual(result.range_summary.valued_dates, ())


# ---- R9 ----


class R9DayEntries(Checks):
    def test_one_entry_per_given_day_in_date_order(self) -> None:
        specs = [
            DaySpec(date(2026, 11, 22), "missing"),
            DaySpec(date(2026, 11, 24)),
            DaySpec(date(2026, 11, 25), "quarantined"),
            DaySpec(TODAY, "partial"),
        ]
        for variant in ([make_day(spec) for spec in specs], (make_day(spec) for spec in specs)):
            result = self.composed(WEEK, specs, days=variant)
            self.assertEqual(
                [entry.local_date for entry in result.days], [spec.local_date for spec in specs]
            )
            self.assertEqual(
                result.range_summary.absent_dates,
                (date(2026, 11, 23), date(2026, 11, 26), date(2026, 11, 27)),
            )
            self.assertTrue(
                all(
                    entry.local_date not in result.range_summary.absent_dates
                    for entry in result.days
                )
            )
        year = range_summary_contract.calendar_year_period(2028, date(2029, 1, 1))
        dates = model_dates(year.first_date, year.last_date)
        self.assertEqual(len(dates), 366)
        specs = [
            DaySpec(day, ("measured", "missing", "partial")[index % 3], first_id=index * 10 + 1)
            for index, day in enumerate(dates)
        ]
        result = self.composed(year, specs)
        self.assertEqual(len(result.days), 366)
        self.assertEqual(populated(result.population).sample_count, 2 * 244)

    def test_entries_carry_state_and_conditions(self) -> None:
        # Every evidence condition the published derive unit reports for Heart Rate, on one partial day.
        PARTIAL_CONDITIONS = (
            "duplicate-grouped",
            "equal-time-conflict",
            "inferred-attribution",
            "source-conflict",
            "unallocatable-interval",
        )
        specs = [
            DaySpec(
                date(2026, 11, 22),
                "measured",
                (3, 200, 60, 80, 1, 2),
                conditions=frozenset({"duplicate-grouped", "inferred-attribution"}),
                publication=("superseded", "conflicted"),
            ),
            DaySpec(
                date(2026, 11, 23),
                "partial",
                (3, 200, 60, 80, 1, 2),
                conditions=frozenset(PARTIAL_CONDITIONS),
                publication=PUBLICATION_NAMES,
            ),
            DaySpec(date(2026, 11, 24), "missing", publication=("newer-evidence-pending",)),
            DaySpec(
                date(2026, 11, 25),
                "failed",
                conditions=frozenset({"source-conflict", "unallocatable-interval"}),
            ),
            DaySpec(
                date(2026, 11, 26),
                "quarantined",
                publication=("reconciliation-failed", "refresh-failed"),
            ),
            DaySpec(
                date(2026, 11, 27), "policy-pending", conditions=frozenset({"equal-time-conflict"})
            ),
            DaySpec(
                TODAY,
                "unresolved",
                conditions=frozenset({"selection-unresolved", "source-conflict"}),
                publication=("reconciliation-pending",),
            ),
        ]
        given = [
            ["superseded", "conflicted", "superseded"],
            set(PUBLICATION_NAMES),
            ("newer-evidence-pending",),
            [],
            frozenset({"reconciliation-failed", "refresh-failed"}),
            (),
            ["reconciliation-pending"] * 3,
        ]
        result = self.composed(
            WEEK,
            specs,
            days=[
                make_day(spec, conditions) for spec, conditions in zip(specs, given, strict=True)
            ],
            publications=given,
        )
        self.assertEqual(
            [entry.primary_state for entry in result.days], [spec.state for spec in specs]
        )
        self.assertEqual(result.days[0].publication_conditions, ("conflicted", "superseded"))
        self.assertEqual(result.days[1].publication_conditions, PUBLICATION_NAMES)
        self.assertEqual(result.days[1].evidence_conditions, PARTIAL_CONDITIONS)
        self.assertEqual(
            result.days[6].evidence_conditions, ("selection-unresolved", "source-conflict")
        )
        for entry, spec in zip(result.days, specs, strict=True):
            self.assertEqual(
                entry.evidence_conditions, build_day_summary(spec).header.evidence_conditions
            )

    def test_entry_populations_equal_their_bodies(self) -> None:
        rng = random.Random(SEED + 4)
        specs = random_specs(rng, week(), 1.0, big=0.3)
        result = self.composed(WEEK, specs)
        for entry, spec in zip(result.days, specs, strict=True):
            figures = figures_in(build_day_summary(spec))
            if spec.state in VALUED_STATES:
                self.assertEqual(entry.population, population_of([figures]))
            else:
                self.assertIsNone(entry.population)
        self.assertEqual(
            result.population,
            population_of(
                [
                    (
                        entry.population.sample_count,
                        entry.population.sum_beats_per_minute,
                        entry.population.minimum_beats_per_minute,
                        entry.population.maximum_beats_per_minute,
                        entry.population.duplicate_groups,
                        entry.population.duplicate_group_members,
                    )
                    for entry in result.days
                    if entry.population is not None
                ]
            ),
        )


# ---- R10 ----


class R10PlainValue(Checks):
    def test_result_fields_are_exact(self) -> None:
        for cls, names in (
            (SamplePopulation, POPULATION_FIELDS),
            (HeartRateDay, DAY_FIELDS),
            (HeartRateRange, RANGE_FIELDS),
        ):
            with self.subTest(cls.__name__):
                self.assertTrue(dataclasses.is_dataclass(cls))
                self.assertTrue(cls.__dataclass_params__.frozen)
                self.assertEqual([item.name for item in dataclasses.fields(cls)], names)
                for name in names:
                    self.assertNotRegex(name, r"complete|watermark|bytes|digest|sha256|average")
                # Every field is required: it has no default, and leaving out any one of them is a TypeError.
                for item in dataclasses.fields(cls):
                    self.assertIs(item.default, dataclasses.MISSING, item.name)
                    self.assertIs(item.default_factory, dataclasses.MISSING, item.name)
                for omitted in names:
                    with (
                        self.subTest(cls=cls.__name__, omitted=omitted),
                        self.assertRaises(TypeError),
                    ):
                        cls(**{name: None for name in names if name != omitted})  # ty: ignore[invalid-argument-type] - one field left out on purpose
                self.assertEqual([getattr(cls(*names), name) for name in names], names)  # ty: ignore[invalid-argument-type] - unchecked values
        self.assertTrue(issubclass(HeartRateRangeFailure, Exception))
        # The operation takes exactly two required keyword-only arguments. A positional call, a missing argument, or an
        # unknown one is Python's TypeError, raised before the unit runs, never a unit failure.
        parameters = list(inspect.signature(compose_heart_rate_range).parameters.values())
        self.assertEqual(
            [(item.name, item.kind, item.default) for item in parameters],
            [
                ("period", inspect.Parameter.KEYWORD_ONLY, inspect.Parameter.empty),
                ("days", inspect.Parameter.KEYWORD_ONLY, inspect.Parameter.empty),
            ],
        )
        for args, kwargs in (
            ((WEEK, ()), {}),
            ((WEEK,), {"days": ()}),
            ((), {"period": WEEK}),
            ((), {"days": ()}),
            ((), {"period": WEEK, "days": (), "extra": 1}),
        ):
            with self.subTest(args=len(args), kwargs=sorted(kwargs)):
                with self.assertRaises(TypeError) as caught:
                    compose_heart_rate_range(*args, **kwargs)  # ty: ignore[too-many-positional-arguments, invalid-argument-type] - a wrong call on purpose
                self.assertNotIsInstance(caught.exception, HeartRateRangeFailure)

    def test_result_value_types_are_exact(self) -> None:
        specs = [
            DaySpec(
                date(2026, 11, 22), "measured", (3, 200, 60, 80, 1, 2), publication=("conflicted",)
            ),
            DaySpec(date(2026, 11, 24), "missing"),
            DaySpec(TODAY, "partial", (1, 1, 1, 1, 0, 0)),
        ]
        result = self.composed(WEEK, specs)
        self.assertEqual(result.composition_version, COMPOSITION_VERSION)
        for entry in result.days:
            self.assertNotIsInstance(entry.local_date, datetime)
        for value in (
            populated(result.population).sample_count,
            populated(result.population).duplicate_groups,
        ):
            self.assertIsNot(type(value), bool)
        self.assertIsNone(result.days[1].population)
        derived = compose(
            WEEK,
            [derived_day(date(2026, 11, 23), "group"), derived_day(date(2026, 11, 24), "empty")],
        )
        self.assert_types(derived)

    def test_result_matches_reference_model_on_generated_ranges(self) -> None:
        rng = random.Random(SEED + 5)
        periods = [
            range_summary_contract.preset_period(7, TODAY),
            range_summary_contract.preset_period(30, TODAY),
            range_summary_contract.preset_period(90, date(2028, 3, 1)),
            range_summary_contract.last_year_period(date(2028, 3, 1)),
            range_summary_contract.calendar_year_period(2028, date(2029, 1, 1)),
            range_summary_contract.calendar_year_period(2026, TODAY),
            range_summary_contract.calendar_month_period(2028, 2, TODAY.replace(year=2029)),
            range_summary_contract.iso_week_period(2026, 53, date(2027, 1, 1)),
            range_summary_contract.custom_period(date(2025, 11, 28), TODAY, TODAY),
            range_summary_contract.custom_period(TODAY, TODAY, TODAY),
        ]
        self.assertEqual({period.kind for period in periods}, set(PERIOD_KIND_NAMES))
        # One whole year composes first, outside any subtest.
        year = range_summary_contract.last_year_period(date(2028, 3, 1))
        specs = random_specs(
            random.Random(SEED + 6), model_dates(year.first_date, year.last_date), 1.0, big=0.1
        )
        self.assertGreater(
            populated(self.composed(year, specs).population).sum_beats_per_minute, 2**53
        )
        over = 0
        for _number, period in enumerate(periods):
            for density in (0.0, 0.35, 0.95):
                with self.subTest(
                    period=period.kind,
                    dates=(period.last_date - period.first_date).days + 1,
                    density=density,
                ):
                    dates = model_dates(period.first_date, period.last_date)
                    specs = random_specs(rng, dates, density, big=0.05)
                    publications = [
                        list(spec.publication) + list(spec.publication[:1])
                        if index % 3 == 0
                        else (set(spec.publication) if index % 3 == 1 else tuple(spec.publication))
                        for index, spec in enumerate(specs)
                    ]
                    days = [
                        make_day(spec, given)
                        for spec, given in zip(specs, publications, strict=True)
                    ]
                    result = self.composed(period, specs, days=days, publications=publications)
                    if (
                        result.population is not None
                        and populated(result.population).sum_beats_per_minute > 2**53
                    ):
                        over += 1
        self.assertGreater(over, 3)

    def test_reprs_carry_no_dates_or_health_values(self) -> None:
        count, total, minimum, maximum, groups, members = MARKER_FIGURES
        population = SamplePopulation(
            count, total, Fraction(total, count), minimum, maximum, groups, members
        )
        entry = HeartRateDay(
            MARKER_DATE,
            "partial",
            ("equal-time-conflict", "duplicate-grouped"),
            ("refresh-failed", "conflicted"),
            population,
        )
        days = [make_day(marker_spec(), ["superseded"])]
        summary = summarize_range(
            measure=HR_MEASURE,
            record_type=HR_RECORD_TYPE,
            period=custom(MARKER_PERIOD_FIRST, MARKER_DATE),
            days=days,
        )
        result = HeartRateRange(V1, summary, (entry, entry), population)
        expected: dict[type, str] = {
            SamplePopulation: "SamplePopulation(...)",
            HeartRateDay: "HeartRateDay(...)",
            HeartRateRange: (
                "HeartRateRange(composition_version='compose-heart-rate-range@1', "
                "measure='heart-rate-summary', record_type='heart-rate', date_count=5, days=2)"
            ),
        }
        for value in (population, entry, result):
            with self.subTest(type(value).__name__):
                for text in (repr(value), str(value), f"{value}", repr([value])):
                    self.assert_marker_free(text)
                    for word in (
                        "1987",
                        "partial",
                        "conflict",
                        "refresh",
                        "superseded",
                        "grouped",
                        "Fraction",
                        "datetime",
                        "RangeSummary",
                        "installation",
                    ):
                        self.assertNotIn(word, text)
                self.assertEqual(repr(value), expected[type(value)])
        empty = HeartRateRange(
            V1,
            summarize_range(measure=HR_MEASURE, record_type=HR_RECORD_TYPE, period=WEEK, days=()),
            (),
            None,
        )
        self.assertEqual(
            repr(empty),
            "HeartRateRange(composition_version='compose-heart-rate-range@1', "
            "measure='heart-rate-summary', record_type='heart-rate', date_count=7, days=0)",
        )
        failure = HeartRateRangeFailure(INVALID)
        self.assertEqual(
            (repr(failure), str(failure)), (f"HeartRateRangeFailure('{INVALID}')", INVALID)
        )


# ---- R11 ----


class R11FailureBoundary(Checks):
    def test_failures_carry_only_their_name(self) -> None:
        # The marker arguments compose; each case below changes one thing.
        valid = compose(**marker_arguments())
        self.assertEqual(populated(valid.population).sample_count, 2 * MARKER_FIGURES[0])
        cases = marker_failure_cases()
        self.assertEqual({case[1] for case in cases}, set(FAILURES))
        for index, (name, expected, _, _, _) in enumerate(cases):
            with self.subTest(name):
                self.check_in_contexts(
                    lambda index=index: marker_failure_cases()[index][2:], expected
                )
        # Each failure is fresh: two calls that fail with the same name raise two distinct exceptions, and the second
        # call leaves the first caller's exception, its traceback and attributes, as it was.
        good = make_day(DaySpec(date(2026, 11, 23)))
        unsupported = forged(good, derivation_version="derive-heart-rate-summary@2")
        for expected, arguments, stand_in in (
            (INVALID, {"period": WEEK, "days": "abc"}, None),
            (INVALID, {"period": WEEK, "days": [good, good]}, None),
            (UNSUPPORTED, {"period": WEEK, "days": [unsupported]}, None),
            (VIOLATED, {"period": WEEK, "days": [good]}, raising(lambda: ValueError(MARKER_TEXT))),
        ):
            with self.subTest(fresh=expected, days=type(arguments["days"]).__name__):
                first = self.captured(arguments, stand_in)
                self.assertEqual(first.args, (expected,))
                first.marker = MARKER_TEXT  # ty: ignore[missing-attribute] - a caller's own annotation of the failure
                first_traceback = first.__traceback__
                first_frames = []
                tb = first_traceback
                while tb is not None:
                    first_frames.append(tb.tb_frame)
                    tb = tb.tb_next
                second = self.captured(arguments, stand_in)
                self.assertIsNot(second, first)
                self.assertEqual(second.args, (expected,))
                self.assertEqual(vars(second), {"failure": expected})
                self.assertIs(first.__traceback__, first_traceback)
                tb, frames = first.__traceback__, []
                while tb is not None:
                    frames.append(tb.tb_frame)
                    tb = tb.tb_next
                self.assertEqual(frames, first_frames)
                self.assertEqual(vars(first), {"failure": expected, "marker": MARKER_TEXT})

    def test_caller_iterable_failures_are_input_invalid(self) -> None:
        # Every exception is built and type-checked before the call, and the iterable must raise exactly it.
        for payload_kind in ("dict", "text", "subclass", "date"):
            for raised in (
                ValueError,
                TypeError,
                StopAsyncIteration,
                OSError,
                RangeSummaryFailure,
                SummaryContractFailure,
                *module_exception_classes(),
            ):
                for stage in ("iter", "next"):
                    with self.subTest(payload=payload_kind, raised=raised.__name__, stage=stage):
                        marker = MARKER_TEXT.encode().decode()
                        named = NamedFailure(INVALID)
                        named.marker = marker
                        payload = {
                            "dict": {"synthetic": marker},
                            "text": marker,
                            "subclass": named,
                            "date": MARKER_DATE,
                        }[payload_kind]
                        value = self.forged(raised, payload)
                        days = RaisingIterable(value, stage)
                        arguments = {"period": WEEK, "days": days}
                        failure = self.captured(arguments)
                        self.raised_exactly(days, value)
                        self.assertEqual(
                            days.calls, ["iter"] if stage == "iter" else ["iter", "next"]
                        )
                        self.check_failure(failure, INVALID, arguments, (payload, value))
        # A caller failure that carries a valid failure name, the unit's own class, is still input-invalid.
        for name in FAILURES:
            for cls in module_exception_classes():
                for stage in ("iter", "next"):
                    with self.subTest(forged=name, cls=cls.__name__, stage=stage):
                        value = self.forged(cls, name.encode().decode())
                        days = RaisingIterable(value, stage)
                        failure = self.captured({"period": WEEK, "days": days})
                        self.raised_exactly(days, value)
                        self.check_failure(failure, INVALID, {"period": WEEK, "days": days})
        # The unit never inspects a caller's exception: its str, repr, attributes, equality, hash, args, and class
        # are never used. The record is checked before anything else touches the exception.
        for base in (
            ValueError,
            OSError,
            CallerFailure,
            RangeSummaryFailure,
            SummaryContractFailure,
            *module_exception_classes(),
        ):
            for stage in ("iter", "next"):
                with self.subTest(recording=base.__name__, stage=stage):
                    calls = []
                    try:
                        raised = recording_exception(base, calls)
                    except Exception as error:  # the reason is reported
                        if base.__module__ == unit.__name__ and base.__name__.startswith("_"):
                            self.skipTest(f"cannot forge a recording {base.__name__}: {error}")
                        raise
                    days = RaisingIterable(raised, stage)
                    self.refused(INVALID, WEEK, days)
                    self.assertEqual(calls, [])
                    self.raised_exactly(days, raised)

    def test_forged_and_poisoned_refusals_are_input_invalid(self) -> None:
        bases = module_exception_classes() + [RangeSummaryFailure, SummaryContractFailure]
        builders = []
        for base in bases:
            for name in FAILURES:
                builders.append(
                    (
                        f"forged {base.__name__} {name}",
                        base,
                        lambda base=base, name=name: self.forged(base, name),
                    )
                )
            for attribute in ("args", "failure", "__str__"):
                builders.append(
                    (
                        f"poisoned {base.__name__}.{attribute}",
                        base,
                        lambda base=base, attribute=attribute: poisoned(base, attribute),
                    )
                )
        for label, base, build in builders:
            for stage in ("iter", "next"):
                for handler in (False, True):
                    with self.subTest(label, stage=stage, handler=handler):
                        try:
                            value = build()
                        except unittest.SkipTest:
                            raise
                        except Exception as error:  # the reason is reported
                            if base.__module__ == unit.__name__ and base.__name__.startswith("_"):
                                self.skipTest(f"cannot forge {label}: {type(error).__name__}")
                            raise
                        days = RaisingIterable(value, stage)
                        arguments = {"period": WEEK, "days": days}
                        if handler:
                            try:
                                raise ValueError(MARKER_TEXT)
                            except ValueError:
                                failure = self.captured(arguments)
                        else:
                            failure = self.captured(arguments)
                        self.raised_exactly(days, value)
                        self.check_failure(failure, INVALID, arguments)

    def test_non_control_base_exceptions_and_groups_are_input_invalid(self) -> None:
        factories = (
            lambda: CallerFailure(MARKER_TEXT),
            lambda: BaseExceptionGroup(MARKER_TEXT, [CallerFailure(MARKER_TEXT)]),
            lambda: ExceptionGroup(MARKER_TEXT, [ValueError(MARKER_TEXT)]),
            lambda: BaseExceptionGroup(MARKER_TEXT, [KeyboardInterrupt(MARKER_TEXT)]),
            lambda: BaseExceptionGroup(
                MARKER_TEXT, [SystemExit(MARKER_TEXT), GeneratorExit(MARKER_TEXT)]
            ),
            lambda: ExceptionGroup(INVALID, [HeartRateRangeFailure(UNSUPPORTED)]),
            lambda: MemoryError(MARKER_TEXT),
            lambda: RecursionError(MARKER_TEXT),
        )
        for number, factory in enumerate(factories):
            for stage in ("iter", "next"):
                for handler in (False, True):
                    with self.subTest(case=number, stage=stage, handler=handler):
                        value = factory()
                        days = RaisingIterable(value, stage)
                        arguments = {"period": WEEK, "days": days}
                        if handler:
                            try:
                                raise ValueError(MARKER_TEXT)
                            except ValueError:
                                failure = self.captured(arguments)
                        else:
                            failure = self.captured(arguments)
                        self.raised_exactly(days, value)
                        self.check_failure(failure, INVALID, arguments)

    def test_process_control_propagates(self) -> None:
        day = make_day(DaySpec(date(2026, 11, 23)))
        for control in (KeyboardInterrupt, SystemExit, GeneratorExit):
            for subtype in (control, type("CallerControl", (control,), {})):
                for phase in ("iter", "next", "summarize_range"):
                    for handler in (False, True):
                        with self.subTest(control=subtype.__name__, phase=phase, handler=handler):
                            raised = subtype(MARKER_TEXT)

                            def call(phase=phase, raised=raised, subtype=subtype):
                                if phase == "summarize_range":
                                    with (
                                        summarize_stand_in(raising(raised)) as calls,
                                        self.assertRaises(subtype) as caught,
                                    ):
                                        compose(WEEK, [day])
                                    self.assertEqual(len(calls), 1)
                                else:
                                    with self.assertRaises(subtype) as caught:
                                        compose(WEEK, RaisingIterable(raised, phase))
                                # Unchanged: the very exception object.
                                self.assertIs(caught.exception, raised)

                            if handler:
                                try:
                                    raise ValueError(MARKER_TEXT)
                                except ValueError:
                                    call()
                            else:
                                call()

    def test_subclasses_are_refused_before_their_hooks_run(self) -> None:
        day = make_day(
            DaySpec(
                date(2026, 11, 23),
                "partial",
                (3, 200, 60, 80, 1, 2),
                conditions=frozenset({"equal-time-conflict"}),
            ),
            ["conflicted"],
        )
        # The unchanged day composes first, outside any subtest.
        self.assertEqual(compose(WEEK, [day]).population, population_of([(3, 200, 60, 80, 1, 2)]))
        cases = 0
        for hook in HOOKS:
            for raised in (ValueError, CallerFailure):
                calls = []
                for label, period, days, arm in hostile_variants(day, WEEK, calls):
                    with self.subTest(hook=hook, raised=raised.__name__, field=label):
                        arm(hook, raised)
                        self.refused(INVALID, period, days)
                        self.assertEqual(calls, [], label)
                        cases += 1
        self.assertGreater(cases, 400)
        # A value of a wrong exact type at every field, including a bool where an int is required, is refused in
        # phase 1: before summarize_range is called, and before an unsupported version on the same summary.
        unsupported = forged(day, derivation_version="derive-heart-rate-summary@2")
        self.refused(UNSUPPORTED, WEEK, [unsupported])
        checked = 0
        for base, version in ((day, "supported"), (unsupported, "unsupported")):
            variants = wrong_type_variants(base, WEEK)
            fields = {label.split(" = ")[0] for label, _, _ in variants}
            for field in COVERAGE_FIELDS:
                self.assertIn(f"coverage.{field}", fields)
            for label, period, days in variants:
                with self.subTest(exact=label, version=version):
                    self.refused(INVALID, period, days)
                    with summarize_stand_in(
                        raising(lambda: ValueError(MARKER_TEXT))
                    ) as stand_in_calls:
                        self.refused(INVALID, period, days)
                    self.assertEqual(
                        stand_in_calls, [], "refused only after summarize_range was called"
                    )
                    checked += 1
        self.assertGreater(checked, 200)

    def test_watermark_times_must_be_utc(self) -> None:
        class UtcLike(tzinfo):
            def utcoffset(self, value):
                return timedelta(0)

            def dst(self, value):
                return timedelta(0)

            def tzname(self, value):
                return "UTC"

        day = make_day(DaySpec(date(2026, 11, 23)))
        position = day.summary.header.watermark.positions[0]
        self.assertIs(position.receipt_time.tzinfo, UTC)
        moment = datetime(2026, 1, 16, 6, tzinfo=UTC)

        class LaterDatetime(datetime):
            pass

        zones = [
            UtcLike(),
            timezone(timedelta(hours=1)),
            timezone(timedelta(hours=-5)),
            timezone(timedelta(0), "UTC"),
            ZoneInfo("UTC"),
            None,
        ]
        bad_times: list[object] = [moment.replace(tzinfo=zone) for zone in zones]
        bad_times.append(LaterDatetime(2026, 1, 16, 6, tzinfo=UTC))
        bad_times.extend(["2026-01-16T06:00:00Z", date(2026, 1, 16), 1768543200])
        for field in ("receipt_time", "processed_at"):
            for bad in bad_times:
                with self.subTest(field=field, value=repr(bad)[:80]):
                    changed = dataclasses.replace(position, **{field: bad})
                    self.refused(
                        INVALID,
                        WEEK,
                        [
                            forged(
                                day,
                                watermark=dataclasses.replace(
                                    day.summary.header.watermark, positions=(changed,)
                                ),
                            )
                        ],
                    )
        # timezone(timedelta(0)) is the UTC object itself in CPython; any UTC datetime built by summary-contract@1
        # composes.
        same = dataclasses.replace(
            position, receipt_time=moment.replace(tzinfo=timezone(timedelta(0)))
        )
        self.assertIs(same.receipt_time.tzinfo, UTC)
        result = compose(
            WEEK,
            [
                forged(
                    day,
                    watermark=dataclasses.replace(day.summary.header.watermark, positions=(same,)),
                )
            ],
        )
        self.assertEqual(result.population, population_of([DEFAULT_FIGURES]))
        self.composed(WEEK, [DaySpec(date(2026, 11, 23))])

    def test_range_contract_refusal_is_input_invalid(self) -> None:
        good = make_day(DaySpec(date(2026, 11, 23)))
        unsupported = forged(
            make_day(DaySpec(date(2026, 11, 24))), derivation_version="derive-heart-rate-summary@2"
        )
        # The real range contract's refusals, for the period and for the days.
        for period, days in (
            (RangePeriod("iso-week", date(2026, 11, 24), TODAY), [good]),
            (custom(date(2026, 11, 24), TODAY), [good]),
            (WEEK, [unsupported, good]),
            (WEEK, [RangeDay(good.summary, ["superseded", "source-conflict"])]),
        ):
            with self.subTest(period=period.kind, days=len(days)):
                self.check_failure(
                    self.captured({"period": period, "days": days}),
                    INVALID,
                    {"period": period, "days": days},
                )
        # A stand-in that raises exactly RangeSummaryFailure, whatever it carries, is input-invalid, unread. Each one
        # is built through the documented constructor, with a name from the range contract's published vocabulary,
        # before the call; other payloads are then installed through the base descriptor.
        payload = {"synthetic": MARKER_TEXT}

        def empty_args():
            # (a) An exact refusal whose args are empty. Always run.
            value = RangeSummaryFailure("range-input-invalid")
            BASE_ARGS.__set__(value, ())
            return value

        def no_failure_attribute():
            # (b) An exact refusal whose failure attribute is removed, wherever it lives: in the instance dictionary, a
            # slot, or a property. A representation that cannot lose it skips this sub-case with its reason.
            value = RangeSummaryFailure("range-input-invalid")
            reason = optional_operation(
                lambda: (delattr(value, "failure"), hasattr(value, "failure"))[1]
            )
            if reason is not None:
                self.skipTest(
                    f"this RangeSummaryFailure cannot lose its failure attribute: {reason}"
                )
            return value

        builders = [
            lambda: RangeSummaryFailure("range-input-invalid"),
            lambda: RangeSummaryFailure("range-period-invalid"),
            lambda: forge(RangeSummaryFailure, payload),
            lambda: forge(RangeSummaryFailure),
            lambda: forge(RangeSummaryFailure, MARKER_TEXT, MARKER_DATE),
            lambda: forge(RangeSummaryFailure, VIOLATED),
            empty_args,
            no_failure_attribute,
        ]
        for number, build in enumerate(builders):
            for days in ([good], [good, unsupported]):
                with self.subTest(stand_in=number, days=len(days)):
                    value = build()
                    self.assertIs(type(value), RangeSummaryFailure)
                    arguments = {"period": WEEK, "days": days}
                    behaviour = raising(value)
                    with summarize_stand_in(behaviour) as calls:
                        failure = self.captured(arguments)
                    self.assertEqual(len(calls), 1)
                    self.raised_exactly(behaviour, value)
                    self.check_failure(failure, INVALID, arguments, (payload,))
        # An exact RangeSummaryFailure whose args hold an object that records its str, repr, equality, hash, and
        # attribute reads: the unit classifies it by type alone and never touches the payload. Always run. A second
        # case also puts the recorder in its failure attribute, where the representation accepts the assignment.
        for days in ([good], [good, unsupported]):
            for also_failure in (False, True):
                with self.subTest(recording_payload=len(days), failure_attribute=also_failure):
                    calls = []
                    value = RangeSummaryFailure("range-input-invalid")
                    recorder = recording_object(calls)
                    BASE_ARGS.__set__(value, (recorder,))
                    if also_failure:
                        # A direct attempt, whatever the representation keeps `failure` in.
                        reason = optional_operation(
                            lambda value=value, recorder=recorder: setattr(
                                value, "failure", recorder
                            )
                        )
                        if reason is not None:
                            self.skipTest(
                                f"this RangeSummaryFailure refuses a failure attribute: {reason}"
                            )
                    behaviour = raising(value)
                    with summarize_stand_in(behaviour):
                        self.refused(INVALID, WEEK, days)
                    self.assertEqual(calls, [])
                    self.raised_exactly(behaviour, value)

    def test_dependency_refusal_subclass_or_wrong_result_is_invariant_violated(self) -> None:
        good = make_day(DaySpec(date(2026, 11, 23)))
        payload = {"synthetic": MARKER_TEXT, "date": MARKER_DATE}

        class CallerRangeFailure(RangeSummaryFailure):
            pass

        raised = [
            lambda: CallerRangeFailure("range-input-invalid"),
            lambda: poisoned(RangeSummaryFailure, "args"),
            lambda: poisoned(RangeSummaryFailure, "failure"),
            lambda: ValueError(MARKER_TEXT, payload),
            lambda: TypeError(MARKER_TEXT),
            lambda: KeyError(MARKER_DATE),
            lambda: RecursionError(MARKER_TEXT),
            lambda: StopIteration(payload),
            lambda: SummaryContractFailure("summary-input-invalid"),
            lambda: ExceptionGroup(MARKER_TEXT, [RangeSummaryFailure("range-input-invalid")]),
            lambda: BaseExceptionGroup(MARKER_TEXT, [CallerFailure(MARKER_TEXT)]),
            lambda: BaseExceptionGroup(MARKER_TEXT, [KeyboardInterrupt(MARKER_TEXT)]),
            lambda: CallerFailure(MARKER_TEXT),
            lambda: HeartRateRangeFailure(INVALID),
            lambda: HeartRateRangeFailure(UNSUPPORTED),
        ]
        raised += [
            lambda cls=cls, name=name: self.forged(cls, name)
            for cls in module_exception_classes()
            for name in FAILURES
        ]
        for number, build in enumerate(raised):
            for handler in (False, True):
                with self.subTest(raised=number, handler=handler):
                    value = build()
                    behaviour = raising(value)
                    arguments = {"period": WEEK, "days": [good]}
                    if handler:
                        try:
                            raise ValueError(MARKER_TEXT)
                        except ValueError:
                            failure = self.captured(arguments, behaviour)
                    else:
                        failure = self.captured(arguments, behaviour)
                    self.raised_exactly(behaviour, value)
                    self.check_failure(failure, VIOLATED, arguments, (payload,))
        results = [
            as_subclass,
            lambda result: dataclasses.astuple(result),
            lambda result: None,
            lambda result: dataclasses.asdict(result),
            lambda result: namespace_of(result),
            lambda result: (result,),
            lambda result: payload,
        ]
        for number, convert in enumerate(results):
            with self.subTest(result=number):
                arguments = {"period": WEEK, "days": [good]}
                self.check_failure(
                    self.captured(arguments, returning(convert)), VIOLATED, arguments, (payload,)
                )
        # Nor a dependency's exception: only its exact type is checked.
        for base in (
            ValueError,
            OSError,
            CallerFailure,
            RangeSummaryFailure,
            SummaryContractFailure,
            *module_exception_classes(),
        ):
            with self.subTest(recording=base.__name__):
                calls = []
                try:
                    raised = recording_exception(base, calls)
                except Exception as error:  # the reason is reported
                    if base.__module__ == unit.__name__ and base.__name__.startswith("_"):
                        self.skipTest(f"cannot forge a recording {base.__name__}: {error}")
                    raise
                behaviour = raising(raised)
                with summarize_stand_in(behaviour) as stand_in_calls:
                    self.refused(VIOLATED, WEEK, [good])
                self.assertEqual(len(stand_in_calls), 1)
                self.assertEqual(calls, [])
                self.raised_exactly(behaviour, raised)

    def test_unexpected_error_after_checks_is_invariant_violated(self) -> None:
        good = make_day(DaySpec(date(2026, 11, 23)))
        missing = make_day(DaySpec(date(2026, 11, 24), "missing"))
        payload = {"synthetic": MARKER_TEXT}
        factories = [
            lambda: ValueError(MARKER_TEXT, payload),
            lambda: TypeError(MARKER_TEXT),
            lambda: CallerFailure(MARKER_TEXT),
            lambda: ExceptionGroup(MARKER_TEXT, [ValueError(MARKER_TEXT)]),
            lambda: BaseExceptionGroup(MARKER_TEXT, [KeyboardInterrupt()]),
            lambda: HeartRateRangeFailure(INVALID),
            lambda: RangeSummaryFailure("range-input-invalid"),
            lambda: ZeroDivisionError(MARKER_TEXT),
        ]
        expected = {
            "good": expected_range(WEEK, [DaySpec(date(2026, 11, 23))]),
            "missing": expected_range(WEEK, [DaySpec(date(2026, 11, 24), "missing")]),
            "both": expected_range(
                WEEK, [DaySpec(date(2026, 11, 23)), DaySpec(date(2026, 11, 24), "missing")]
            ),
            "none": expected_range(WEEK, []),
        }
        given = {"good": [good], "missing": [missing], "both": [good, missing], "none": []}

        # Conditional probes of the unit's own code. hashlib.sha256, which R6 names for the digest, raises only when the
        # unit's own module calls it, so a dependency that hashes is unaffected; a unit that bound it at import never
        # reaches the replacement and must compose normally. Constructing the unit's own value classes raises through
        # the class object itself, so the name, its identity, and exact-type checks against it are unchanged. Where a
        # fault was injected, the failure must be exactly invariant-violated and carry no input.
        def probe(name, factory):
            if name == "sha256":
                return digest_raising(factory)
            return construction_raising(getattr(unit, name), factory)

        probes = [
            ("sha256", "good"),
            ("sha256", "both"),
            ("SamplePopulation", "good"),
            ("HeartRateDay", "missing"),
            ("HeartRateRange", "missing"),
            ("HeartRateRange", "none"),
        ]
        for name, key in probes:
            for number, factory in enumerate(factories):
                with self.subTest(name=name, raised=number, days=key):
                    arguments = {"period": WEEK, "days": list(given[key])}
                    outcome = None
                    with probe(name, factory) as calls:
                        try:
                            outcome = compose_heart_rate_range(**arguments)
                        except HeartRateRangeFailure as failure:
                            outcome = failure
                    if calls:
                        self.assertIsInstance(
                            outcome, HeartRateRangeFailure, f"{name} raised, yet the call composed"
                        )
                        self.check_failure(
                            cast(HeartRateRangeFailure, outcome), VIOLATED, arguments, (payload,)
                        )
                    else:
                        self.assertNotIsInstance(
                            outcome, HeartRateRangeFailure, f"{name} was never reached"
                        )
                        self.assert_types(cast(HeartRateRange, outcome))
                        self.assertEqual(outcome, expected[key])
        # Process control from the unit's own code still propagates, as the very object raised, when it is reached.
        for name in ("sha256", "HeartRateRange"):
            for control in (KeyboardInterrupt, SystemExit, GeneratorExit):
                raised = control(MARKER_TEXT)
                with self.subTest(control=control.__name__, name=name):
                    outcome = None
                    with probe(name, lambda raised=raised: raised) as calls:
                        try:
                            outcome = compose(WEEK, [good])
                        except control as caught:
                            outcome = caught
                    if calls:
                        self.assertIs(outcome, raised)
                    else:
                        self.assertEqual(outcome, expected["good"])

    def test_failure_precedence_is_fixed(self) -> None:
        good = make_day(DaySpec(date(2026, 11, 23)))
        later = make_day(DaySpec(date(2026, 11, 25)))
        unsupported = forged(
            make_day(DaySpec(date(2026, 11, 24))), derivation_version="derive-heart-rate-summary@2"
        )
        unsupported_late = forged(
            make_day(DaySpec(TODAY, "missing")), derivation_version="derive-heart-rate-summary@3"
        )
        bad_body = with_body(make_day(DaySpec(date(2026, 11, 26))), body_of(1, 70, 60, 80))
        bad_digest = forged(make_day(DaySpec(date(2026, 11, 26))), digest=sha(b"other"))
        phase_one = [
            forged(make_day(DaySpec(date(2026, 11, 27))), primary_state=NamedFailure("measured")),
            forged(make_day(DaySpec(date(2026, 11, 27))), coverage=Coverage(True, 0, 0, 0, 0, 0)),
            RangeDay(make_day(DaySpec(date(2026, 11, 27))).summary, iter(())),
        ]
        # A phase 1 fault comes first, whatever follows it, and summarize_range is then never called.
        for number, fault in enumerate(phase_one):
            for days in (
                [unsupported, fault],
                [fault, unsupported],
                [good, bad_body, fault],
                [unsupported, bad_digest, fault],
                [later, good, fault],
            ):
                with self.subTest(phase_one=number, days=len(days)):
                    self.refused(INVALID, WEEK, days)
                    with summarize_stand_in(raising(lambda: ValueError(MARKER_TEXT))) as calls:
                        self.refused(INVALID, WEEK, days)
                    self.assertEqual(calls, [])
                    with summarize_stand_in(returning(as_subclass)) as calls:
                        self.refused(INVALID, WEEK, days)
                    self.assertEqual(calls, [])
            with self.subTest(phase_one=number, period="invalid"):
                self.refused(INVALID, ("custom", date(2026, 11, 22), TODAY), [unsupported])
        # The range contract's refusal comes before an unsupported version and before body faults.
        for days in (
            [unsupported, good],
            [good, unsupported, unsupported],
            [unsupported, bad_body, good],
            [RangeDay(unsupported.summary, ["source-conflict"])],
        ):
            with self.subTest(range_refusal=len(days)):
                self.refused(INVALID, WEEK, days)
        self.refused(INVALID, custom(date(2026, 11, 25), TODAY), [unsupported])
        refusal = RangeSummaryFailure("range-input-invalid")
        behaviour = raising(refusal)
        with summarize_stand_in(behaviour):
            self.refused(INVALID, WEEK, [good, unsupported, bad_body])
        self.raised_exactly(behaviour, refusal)
        # An unexpected exception or result from summarize_range comes before an unsupported version too (settles).
        with summarize_stand_in(returning(as_subclass)):
            self.refused(VIOLATED, WEEK, [good, unsupported, bad_body])
        defect = ValueError(MARKER_TEXT)
        behaviour = raising(defect)
        with summarize_stand_in(behaviour):
            self.refused(VIOLATED, WEEK, [unsupported])
        self.raised_exactly(behaviour, defect)
        # An unsupported version comes before every body or digest fault, on any day, in either order.
        for fault in (
            bad_body,
            bad_digest,
            forged(later, body=None, digest=None),
            with_body(make_day(DaySpec(date(2026, 11, 26), "missing")), body_of(1, 70, 70, 70)),
        ):
            for days in (
                [fault, unsupported_late],
                [unsupported, fault],
                [good, unsupported, fault, unsupported_late],
            ):
                with self.subTest(body_fault=fault.summary.header.local_date, days=len(days)):
                    self.refused(UNSUPPORTED, WEEK, days)
        # With no unsupported version, the body fault is reported.
        self.refused(INVALID, WEEK, [good, bad_body])
        self.refused(INVALID, WEEK, [good, bad_digest])

    def test_active_handler_throw_and_exit_contexts_are_discarded(self) -> None:
        good = make_day(DaySpec(date(2026, 11, 23)))
        cases = [
            (
                INVALID,
                lambda: {
                    "period": WEEK,
                    "days": RaisingIterable(forge(HeartRateRangeFailure, UNSUPPORTED), "next"),
                },
                None,
            ),
            (
                INVALID,
                lambda: {"period": WEEK, "days": [with_body(good, body_of(1, 70, 60, 80))]},
                None,
            ),
            (INVALID, lambda: {"period": WEEK, "days": [good, good]}, None),
            (
                UNSUPPORTED,
                lambda: {
                    "period": WEEK,
                    "days": [forged(good, derivation_version=MARKER_DERIVATION)],
                },
                None,
            ),
            (VIOLATED, lambda: {"period": WEEK, "days": [good]}, raising(ValueError(MARKER_TEXT))),
        ]
        for expected, arguments_factory, stand_in in cases:
            with self.subTest(expected=expected, stand_in=stand_in is not None):
                arguments = arguments_factory()
                outcomes = []

                def suspended(outcomes=outcomes, arguments=arguments, stand_in=stand_in):
                    try:
                        yield
                    except ValueError:
                        outcomes.append(self.captured(arguments, stand_in))

                generator = suspended()
                next(generator)
                with self.assertRaises(StopIteration):
                    generator.throw(ValueError(MARKER_TEXT, MARKER_DATE))
                self.check_failure(outcomes.pop(), expected, arguments)
                arguments = arguments_factory()
                test = self

                class ExitCheck:
                    def __enter__(self):
                        return self

                    def __exit__(
                        self,
                        *exception,
                        outcomes=outcomes,
                        test=test,
                        arguments=arguments,
                        stand_in=stand_in,
                    ):
                        outcomes.append(test.captured(arguments, stand_in))
                        return True

                with ExitCheck():
                    raise ValueError(MARKER_TEXT, MARKER_DATE)
                self.check_failure(outcomes.pop(), expected, arguments)
                # Nested: a caller's handler inside another caller's handler.
                arguments = arguments_factory()
                try:
                    raise KeyError(MARKER_TEXT)
                except KeyError:
                    try:
                        raise ValueError(MARKER_DATE)
                    except ValueError:
                        failure = self.captured(arguments, stand_in)
                self.check_failure(failure, expected, arguments)


if __name__ == "__main__":
    unittest.main()
