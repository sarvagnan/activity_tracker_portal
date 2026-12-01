from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from typing import cast

PROJECT_ROOT = Path(__file__).resolve().parents[2]
REQUIRED_KEYS = {
    "contract_schema",
    "scope",
    "version",
    "kind",
    "purpose",
    "inputs",
    "outputs",
    "named_failures",
    "observable_effects",
    "authority",
    "dependencies",
    "acceptance_oracle",
}
SCOPE = "compose-heart-rate-range"
CONTRACT_PATH = "governance/scopes/compose-heart-rate-range.1.json"
SPEC_PATH = "packs/compose-heart-rate-range-1.spec.md"
EFFECTS_PATH = "packs/compose-heart-rate-range-1.effects.json"
NAMED_FAILURES = [
    ("heart-rate-range-input-invalid", "invariant-refusal"),
    ("heart-rate-range-derivation-unsupported", "refusal"),
    ("heart-rate-range-invariant-violated", "invariant-refusal"),
]
DEPENDENCIES = [
    {"scope": "range-summary-contract", "version": "1"},
    {"scope": "derive-heart-rate-summary", "version": "1"},
    {"scope": "summary-contract", "version": "1"},
]
INPUTS = ["range_period", "daily_heart_rate_summaries", "publication_conditions"]
OUTPUTS = ["heart_rate_range", "heart_rate_range_failure"]
CALL_SHAPE = "`compose_heart_rate_range(*, period, days) -> HeartRateRange`"
CONSTANTS = (
    '`COMPOSITION_VERSION = "compose-heart-rate-range@1"`',
    '`SUPPORTED_DERIVATION_VERSIONS = ("derive-heart-rate-summary@1",)`',
    '`FAILURES = ("heart-rate-range-input-invalid", "heart-rate-range-derivation-unsupported", '
    '"heart-rate-range-invariant-violated")`',
)
# derive-heart-rate-summary@1 R11's body keys, which this unit reads (R6).
BODY_KEYS = (
    "duplicate_group_members",
    "duplicate_groups",
    "maximum_beats_per_minute",
    "minimum_beats_per_minute",
    "sample_count",
    "sum_beats_per_minute",
)
VALUES = (
    "SamplePopulation(",
    "HeartRateDay(local_date, primary_state, evidence_conditions, publication_conditions, population)",
    "HeartRateRange(composition_version, range_summary, days, population)",
    "HeartRateRangeFailure(",
)


def load(path: str) -> dict:
    return json.loads((PROJECT_ROOT / path).read_text(encoding="utf-8"))


def spec_text() -> str:
    return (PROJECT_ROOT / SPEC_PATH).read_text(encoding="utf-8")


class ComposeHeartRateRangeContractTest(unittest.TestCase):
    def test_compose_heart_rate_range_contract_has_required_shape(self) -> None:
        contract = load(CONTRACT_PATH)

        self.assertEqual(set(contract), REQUIRED_KEYS)
        self.assertEqual(contract["contract_schema"], 1)
        self.assertEqual(contract["scope"], SCOPE)
        self.assertEqual(contract["version"], "1")
        self.assertEqual(contract["kind"], "leaf")
        self.assertTrue(contract["purpose"])
        self.assertEqual([item["name"] for item in contract["inputs"]], INPUTS)
        self.assertEqual({item["mode"] for item in contract["inputs"]}, {"pure"})
        self.assertEqual([item["name"] for item in contract["outputs"]], OUTPUTS)
        for failure in contract["named_failures"]:
            self.assertEqual(set(failure), {"name", "outcome"})
        self.assertEqual(
            [(item["name"], item["outcome"]) for item in contract["named_failures"]], NAMED_FAILURES
        )
        self.assertEqual(contract["observable_effects"], [])
        self.assertEqual(contract["dependencies"], DEPENDENCIES)
        self.assertEqual(set(contract["authority"]), {"owns", "does_not_own"})
        self.assertTrue(contract["authority"]["owns"])
        self.assertTrue(contract["authority"]["does_not_own"])
        oracle = contract["acceptance_oracle"]
        self.assertNotIn("freeze_state", oracle)
        self.assertEqual(oracle["specification"], SPEC_PATH)
        self.assertEqual(
            oracle["executable_tests"],
            {"python": "tests/acceptance/test_compose_heart_rate_range_1.py"},
        )
        self.assertEqual(oracle["runner"], "tests/acceptance/run_compose_heart_rate_range_1.sh")
        self.assertEqual(oracle["languages"], ["python"])
        self.assertTrue((PROJECT_ROOT / oracle["specification"]).is_file(), oracle["specification"])

    def test_effects_declaration_is_empty(self) -> None:
        self.assertEqual(load(EFFECTS_PATH), {"effects_format": 1, "effects": []})

    def test_failures_and_interface_are_documented(self) -> None:
        spec = spec_text()
        self.assertIn("**Status:**", spec)
        for name, _ in NAMED_FAILURES:
            self.assertRegex(name, r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
            self.assertIn(f"`{name}`", spec)
        for constant in CONSTANTS:
            self.assertIn(constant, spec)
        self.assertIn(CALL_SHAPE, spec)
        for value in VALUES:
            self.assertIn(value, spec)
        for key in BODY_KEYS:
            self.assertIn(f'"{key}"', spec)
        for heading in (
            "## Interface",
            "## Requirements",
            "## Decisions for the Operator",
            "## Freeze prerequisites",
            "## Residuals",
        ):
            self.assertIn(heading, spec)

    def test_requirements_are_numbered_and_each_proposes_tests(self) -> None:
        spec = spec_text()
        numbers = [int(n) for n in re.findall(r"^### R(\d+) — ", spec, flags=re.MULTILINE)]
        self.assertTrue(numbers)
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))
        sections = re.split(r"^### R\d+ — ", spec, flags=re.MULTILINE)[1:]
        names: list[str] = []
        for section in sections:
            section = section.split("\n## ", 1)[0]
            line = next(
                (ln for ln in section.splitlines() if ln.startswith("Proposed tests: ")), None
            )
            self.assertIsNotNone(line, section.splitlines()[0])
            names.extend(re.findall(r"`(test_[a-z0-9_]+)`", cast(str, line)))
        self.assertEqual(len(names), len(set(names)))
        self.assertIn(f"{len(names)} tests, one per proposed name", spec)

    def test_decisions_are_numbered_and_each_recommends(self) -> None:
        spec = spec_text()
        section = spec.split("## Decisions for the Operator", 1)[1].split("\n## ", 1)[0]
        items = re.split(r"^(\d+)\. ", section, flags=re.MULTILINE)[1:]
        numbers = [int(n) for n in items[0::2]]
        self.assertTrue(numbers)
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))
        for number, body in zip(numbers, items[1::2], strict=True):
            self.assertTrue(
                "**Recommended:**" in body or "**Settled (" in body, f"Decision {number}"
            )
            self.assertIn("Alternative", body, f"Decision {number}")

    def test_vocabulary_comes_from_the_published_dependencies(self) -> None:
        from activity_tracker_portal import (
            derive_heart_rate_summary,
            range_summary_contract,
            summary_contract,
        )

        spec = spec_text()
        self.assertEqual(
            derive_heart_rate_summary.DERIVATION_VERSION, "derive-heart-rate-summary@1"
        )
        self.assertIn(
            derive_heart_rate_summary.RECORD_TYPE,
            summary_contract.MEASURES[derive_heart_rate_summary.MEASURE],
        )
        self.assertIn(f'`"{derive_heart_rate_summary.MEASURE}"`', spec)
        self.assertIn(f'`"{derive_heart_rate_summary.RECORD_TYPE}"`', spec)
        self.assertEqual(range_summary_contract.CONTRACT_VERSION, "range-summary-contract@1")
        for name in (
            "summarize_range",
            "RangeDay",
            "RangePeriod",
            "RangeSummary",
            "RangeSummaryFailure",
        ):
            self.assertTrue(hasattr(range_summary_contract, name), name)
            self.assertIn(f"`{name}", spec)
        self.assertIn("valued_dates", spec)
        self.assertIn("body_sha256", spec)
        self.assertIn("PUBLICATION_CONDITIONS", spec)
        for name in (
            "HealthSummary",
            "SummaryHeader",
            "Coverage",
            "DataWatermark",
            "DeliveryPosition",
        ):
            self.assertTrue(hasattr(summary_contract, name), name)
            self.assertIn(f"`{name}`", spec)

    def test_scope_map_row_does_not_contradict_contract(self) -> None:
        contract = load(CONTRACT_PATH)
        scope_map = (PROJECT_ROOT / "docs/governance/scope-map.md").read_text(encoding="utf-8")
        row = next(line for line in scope_map.splitlines() if line.startswith(f"| `{SCOPE}` |"))
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        self.assertEqual(cells[1], "leaf")
        listed = set(re.findall(r"`([a-z0-9-]+)`", cells[-1]))
        self.assertEqual(listed, {item["scope"] for item in contract["dependencies"]})
        self.assertIn("interpolation", cells[4])


if __name__ == "__main__":
    unittest.main()
