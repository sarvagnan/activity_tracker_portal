from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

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
SCOPE = "compose-steps-range"
CONTRACT_PATH = "governance/scopes/compose-steps-range.1.json"
SPEC_PATH = "packs/compose-steps-range-1.spec.md"
EFFECTS_PATH = "packs/compose-steps-range-1.effects.json"
# The failure names and order all four compose units share.
NAMED_FAILURES = [
    ("steps-range-input-invalid", "invariant-refusal"),
    ("steps-range-derivation-unsupported", "refusal"),
    ("steps-range-invariant-violated", "invariant-refusal"),
]
DEPENDENCIES = [
    {"scope": "range-summary-contract", "version": "1"},
    {"scope": "derive-daily-steps", "version": "1"},
    {"scope": "summary-contract", "version": "1"},
]
INPUTS = ["range_period", "daily_steps_summaries", "publication_conditions"]
OUTPUTS = ["steps_range", "steps_range_failure"]
CALL_SHAPE = "compose_steps_range(*, period, days) -> StepsRange"
STEPS_RANGE_FIELDS = ("composition_version", "range_summary", "days", "total_steps")
STEPS_DAY_FIELDS = (
    "local_date",
    "primary_state",
    "evidence_conditions",
    "publication_conditions",
    "steps",
)
SHARED_TESTS = (
    "test_reprs_carry_no_dates_or_health_values",
    "test_failures_follow_the_shared_precedence",
)
AMENDMENT_MARKER = "amended at Gate A on 2026-12-01 after the recommendation reviewers' takes"
STALE_PHRASES = (
    "if the Operator agrees",
    "could also say",
    "for the Operator to apply",
    "For the drafter to apply",
)


def load(path: str) -> dict:
    return json.loads((PROJECT_ROOT / path).read_text(encoding="utf-8"))


class ComposeStepsRangeContractTest(unittest.TestCase):
    def test_compose_steps_range_contract_has_required_shape(self) -> None:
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
            oracle["executable_tests"], {"python": "tests/acceptance/test_compose_steps_range_1.py"}
        )
        self.assertEqual(oracle["runner"], "tests/acceptance/run_compose_steps_range_1.sh")
        self.assertEqual(oracle["languages"], ["python"])
        self.assertTrue((PROJECT_ROOT / oracle["specification"]).is_file(), oracle["specification"])

    def test_effects_declaration_is_empty(self) -> None:
        self.assertEqual(load(EFFECTS_PATH), {"effects_format": 1, "effects": []})

    def test_failures_and_interface_are_documented(self) -> None:
        spec = (PROJECT_ROOT / SPEC_PATH).read_text(encoding="utf-8")
        self.assertIn("**Status:**", spec)
        for name, _ in NAMED_FAILURES:
            self.assertRegex(name, r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
            self.assertTrue(name.startswith("steps-range-"), name)
            self.assertIn(f"`{name}`", spec)
        failures = ", ".join(f'"{name}"' for name, _ in NAMED_FAILURES)
        self.assertIn(f"`FAILURES = ({failures})`", spec)
        self.assertIn('`COMPOSITION_VERSION = "compose-steps-range@1"`', spec)
        self.assertNotIn("CONTRACT_VERSION", spec)
        self.assertIn('`MEASURE = "daily-steps"`', spec)
        self.assertIn('`RECORD_TYPE = "steps"`', spec)
        self.assertIn('`SUPPORTED_DERIVATION_VERSIONS = ("derive-daily-steps@1",)`', spec)
        self.assertIn(f"`DAILY_STEPS_MAX = {2**53 - 1}`", spec)
        self.assertIn(CALL_SHAPE, spec)
        for field in STEPS_RANGE_FIELDS:
            self.assertIn(f"`{field}`", spec)
        self.assertIn("`StepsDay(" + ", ".join(STEPS_DAY_FIELDS) + ")`", spec)
        self.assertNotIn("DailySteps(local_date, steps)`:", spec)
        self.assertIn("Processor versions are not checked", spec)
        self.assertIn("`datetime.timezone.utc`", spec)
        for phrase in STALE_PHRASES:
            self.assertNotIn(phrase, spec)
        for name in SHARED_TESTS:
            self.assertIn(f"`{name}`", spec)
        for heading in (
            "## Decisions for the Operator",
            "## Proposed scope-map change",
            "## Freeze prerequisites",
            "## Residuals",
        ):
            self.assertIn(heading, spec)

    def test_requirements_are_numbered_and_each_proposes_tests(self) -> None:
        spec = (PROJECT_ROOT / SPEC_PATH).read_text(encoding="utf-8")
        numbers = [int(n) for n in re.findall(r"^### R(\d+) — ", spec, flags=re.MULTILINE)]
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))
        sections = re.split(r"^### R\d+ — ", spec, flags=re.MULTILINE)[1:]
        names: list[str] = []
        for section in sections:
            section = section.split("\n## ", 1)[0]
            line = next(
                (ln for ln in section.splitlines() if ln.startswith("Proposed tests: ")), None
            )
            self.assertIsNotNone(line, section.splitlines()[0])
            names.extend(re.findall(r"`(test_[a-z0-9_]+)`", str(line)))
        self.assertEqual(len(names), len(set(names)))
        self.assertIn(f"{len(names)} tests, one per proposed name", spec)

    def test_decisions_are_numbered_and_each_recommends(self) -> None:
        spec = (PROJECT_ROOT / SPEC_PATH).read_text(encoding="utf-8")
        section = spec.split("## Decisions for the Operator", 1)[1].split("\n## ", 1)[0]
        numbers = [int(n) for n in re.findall(r"^(\d+)\. \*\*", section, flags=re.MULTILINE)]
        self.assertTrue(numbers)
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))
        items = re.split(r"^\d+\. \*\*", section, flags=re.MULTILINE)[1:]
        for item in items:
            self.assertRegex(item, r"\*\*Recommended( \([^)]*\))?:\*\*", item.splitlines()[0])
            self.assertIn("Alternative", item, item.splitlines()[0])
        amended = [
            int(n) for n, body in zip(numbers, items, strict=False) if AMENDMENT_MARKER in body
        ]
        self.assertEqual(amended, [1, 4, 7, 10, 12])

    def test_dependency_names_are_published_names(self) -> None:
        from activity_tracker_portal import (
            derive_daily_steps,
            range_summary_contract,
            summary_contract,
        )

        spec = (PROJECT_ROOT / SPEC_PATH).read_text(encoding="utf-8")
        self.assertEqual(derive_daily_steps.MEASURE, "daily-steps")
        self.assertEqual(derive_daily_steps.RECORD_TYPE, "steps")
        self.assertEqual(derive_daily_steps.DERIVATION_VERSION, "derive-daily-steps@1")
        self.assertIn(
            derive_daily_steps.RECORD_TYPE, summary_contract.MEASURES[derive_daily_steps.MEASURE]
        )
        # DAILY_STEPS_MAX mirrors the derive unit's own cap on a daily total.
        self.assertIn("daily-steps-total-out-of-range", derive_daily_steps.FAILURES)
        self.assertEqual(
            range_summary_contract.FAILURES, ("range-period-invalid", "range-input-invalid")
        )
        for name in range_summary_contract.FAILURES:
            self.assertIn(f"`{name}`", spec)
        for field in (
            "valued_dates",
            "absent_dates",
            "primary_state_counts",
            "coverage",
            "complete",
        ):
            self.assertIn(field, range_summary_contract.RangeSummary.__dataclass_fields__)
            self.assertIn(f"`{field}`", spec)
        for name in ("summarize_range", "RangeDay", "RangePeriod", "RangeSummary"):
            self.assertTrue(hasattr(range_summary_contract, name), name)
            self.assertIn(f"`{name}`", spec)
        for name in (
            "HealthSummary",
            "SummaryHeader",
            "Coverage",
            "DataWatermark",
            "DeliveryPosition",
        ):
            self.assertTrue(hasattr(summary_contract, name), name)
            self.assertIn(f"`{name}`", spec)
        for state in ("measured", "partial", "missing", "unresolved"):
            self.assertIn(state, summary_contract.PRIMARY_STATES)
        for condition in ("selection-unresolved", "unallocatable-interval"):
            self.assertIn(condition, summary_contract.EVIDENCE_CONDITIONS)
            self.assertIn(f"`{condition}`", spec)

    def test_scope_map_row_does_not_contradict_contract(self) -> None:
        contract = load(CONTRACT_PATH)
        scope_map = (PROJECT_ROOT / "docs/governance/scope-map.md").read_text(encoding="utf-8")
        row = next(line for line in scope_map.splitlines() if line.startswith(f"| `{SCOPE}` |"))
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        self.assertEqual(cells[1], "leaf")
        self.assertIn("safe known", cells[4])
        listed = set(re.findall(r"`([a-z0-9-]+)`", cells[-1]))
        self.assertEqual(listed, {item["scope"] for item in contract["dependencies"]})


if __name__ == "__main__":
    unittest.main()
