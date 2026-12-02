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
SCOPE = "compose-weight-range"
CONTRACT_PATH = "governance/scopes/compose-weight-range.1.json"
SPEC_PATH = "packs/compose-weight-range-1.spec.md"
EFFECTS_PATH = "packs/compose-weight-range-1.effects.json"
NAMED_FAILURES = [
    ("weight-range-input-invalid", "invariant-refusal"),
    ("weight-range-derivation-unsupported", "refusal"),
    ("weight-range-invariant-violated", "invariant-refusal"),
]
DEPENDENCIES = [
    {"scope": "range-summary-contract", "version": "1"},
    {"scope": "derive-weight-series", "version": "1"},
    {"scope": "summary-contract", "version": "1"},
]
INPUTS = ["range_period", "daily_weight_summaries", "publication_conditions"]
OUTPUTS = ["weight_range", "weight_range_failure"]
CALL_SHAPE = "compose_weight_range(*, period, days) -> WeightRange"
DAY_FIELDS = (
    "WeightDay(local_date, primary_state, evidence_conditions, publication_conditions, point)"
)
RESULT_FIELDS = "WeightRange(composition_version, range_summary, days, latest)"
AMENDED = "amended at Gate A on 2026-12-01 after the recommendation reviewers' takes"
# Decisions the Operator amended at Gate A.
AMENDED_DECISIONS = (1, 2, 3, 5, 6, 7, 8, 10)
# Conditional wording that no longer fits a decided draft.
STALE_PHRASES = (
    "if the Operator agrees",
    "could also say",
    "for the Operator to apply",
    "still asks the Operator",
)
# The derive unit's reported conditions that a Weight range shows on its points.
REPORTED_CONDITIONS = ("duplicate-grouped", "equal-time-conflict")
# Nothing in a Weight range may claim any of these (scope-map row, ADR 0041).
NO_JUDGEMENT = ("average", "interpolation", "trend", "BMI", "change judgment")


def load(path: str) -> dict:
    return json.loads((PROJECT_ROOT / path).read_text(encoding="utf-8"))


def scope_map_row() -> list[str]:
    scope_map = (PROJECT_ROOT / "docs/governance/scope-map.md").read_text(encoding="utf-8")
    row = next(line for line in scope_map.splitlines() if line.startswith(f"| `{SCOPE}` |"))
    return [cell.strip() for cell in row.strip().strip("|").split("|")]


class ComposeWeightRangeContractTest(unittest.TestCase):
    def test_compose_weight_range_contract_has_required_shape(self) -> None:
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
            {"python": "tests/acceptance/test_compose_weight_range_1.py"},
        )
        self.assertEqual(oracle["runner"], "tests/acceptance/run_compose_weight_range_1.sh")
        self.assertEqual(oracle["languages"], ["python"])
        self.assertTrue((PROJECT_ROOT / oracle["specification"]).is_file(), oracle["specification"])

    def test_effects_declaration_is_empty(self) -> None:
        self.assertEqual(load(EFFECTS_PATH), {"effects_format": 1, "effects": []})

    def test_contract_claims_no_aggregate_or_judgement(self) -> None:
        contract = load(CONTRACT_PATH)
        result = next(item for item in contract["outputs"] if item["name"] == "weight_range")[
            "description"
        ]
        self.assertIn("No average, interpolation, trend, BMI, change judgment", result)
        does_not_own = " ".join(contract["authority"]["does_not_own"])
        for word in NO_JUDGEMENT:
            self.assertIn(word, contract["purpose"])
            self.assertIn(word, does_not_own)

    def test_failures_and_interface_are_documented(self) -> None:
        spec = (PROJECT_ROOT / SPEC_PATH).read_text(encoding="utf-8")
        self.assertIn("**Status:**", spec)
        for name, _ in NAMED_FAILURES:
            self.assertRegex(name, r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
            self.assertIn(f"`{name}`", spec)
        self.assertIn('`COMPOSITION_VERSION = "compose-weight-range@1"`', spec)
        self.assertIn('`MEASURE = "weight-series"`', spec)
        self.assertIn('`RECORD_TYPE = "weight"`', spec)
        self.assertIn('`SUPPORTED_DERIVATION_VERSIONS = ("derive-weight-series@1",)`', spec)
        self.assertNotIn("WeightDayPoint(", spec.split("## Decisions for the Operator", 1)[0])
        self.assertNotIn("latest_withheld_dates", spec.split("## Decisions for the Operator", 1)[0])
        failures = ", ".join(f'"{name}"' for name, _ in NAMED_FAILURES)
        self.assertIn(f"`FAILURES = ({failures})`", spec)
        for text in (
            CALL_SHAPE,
            DAY_FIELDS,
            RESULT_FIELDS,
            "decode_weight_series_body",
            "summarize_range",
        ):
            self.assertIn(text, spec)
        for heading in ("## Decisions for the Operator", "## Freeze prerequisites", "## Residuals"):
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
            names.extend(re.findall(r"`(test_[a-z0-9_]+)`", cast(str, line)))
        self.assertEqual(len(names), len(set(names)))
        self.assertIn(f"{len(names)} tests, one per proposed name in R1–R{len(numbers)}", spec)

    def test_decisions_are_numbered_and_each_recommends(self) -> None:
        spec = (PROJECT_ROOT / SPEC_PATH).read_text(encoding="utf-8")
        section = spec.split("## Decisions for the Operator", 1)[1].split("\n## ", 1)[0]
        numbers = [int(n) for n in re.findall(r"^(\d+)\. \*\*", section, flags=re.MULTILINE)]
        self.assertTrue(numbers)
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))
        items = re.split(r"^\d+\. \*\*", section, flags=re.MULTILINE)[1:]
        for item in items:
            self.assertRegex(item, r"\*\*Recommended(?: \([^)]*\))?:\*\*", item.splitlines()[0])
            self.assertIn("Alternative", item, item.splitlines()[0])
        for number in AMENDED_DECISIONS:
            self.assertIn(AMENDED, items[number - 1], items[number - 1].splitlines()[0])
        for phrase in STALE_PHRASES:
            self.assertNotIn(phrase, spec)

    def test_failure_boundary_design_is_required(self) -> None:
        spec = (PROJECT_ROOT / SPEC_PATH).read_text(encoding="utf-8")
        for name in (
            "test_subclasses_are_refused_without_running_their_code",
            "test_forged_refusals_are_input_invalid",
            "test_poisoned_exception_subclasses_are_never_inspected",
            "test_base_exceptions_and_groups_are_classified_by_phase",
            "test_reprs_carry_no_dates_or_health_values",
            "test_process_control_propagates",
            "test_dependency_failures_are_translated",
            "test_unexpected_dependency_results_are_invariant_violated",
            "test_failure_precedence_is_types_range_derivation_then_body",
            "test_valued_body_must_match_its_digest",
            "test_day_without_value_must_have_no_body",
            "test_measured_day_with_withheld_latest_is_input_invalid",
            "test_days_that_are_not_a_list_of_days_are_refused",
            "test_watermark_times_must_be_exactly_utc",
            "test_processor_versions_are_not_checked",
            "test_active_handler_contexts_are_discarded",
        ):
            self.assertIn(f"`{name}`", spec)
        for control in (
            "KeyboardInterrupt",
            "SystemExit",
            "GeneratorExit",
            "ExceptionGroup",
            "BaseExceptionGroup",
        ):
            self.assertIn(f"`{control}`", spec)
        self.assertIn('`vars(failure)` is exactly `{"failure": failure}`', spec)

    def test_names_come_from_published_units(self) -> None:
        from activity_tracker_portal import (
            derive_weight_series,
            range_summary_contract,
            summary_contract,
        )

        spec = (PROJECT_ROOT / SPEC_PATH).read_text(encoding="utf-8")
        self.assertEqual(
            (derive_weight_series.MEASURE, derive_weight_series.RECORD_TYPE),
            ("weight-series", "weight"),
        )
        self.assertIn(
            derive_weight_series.RECORD_TYPE,
            summary_contract.MEASURES[derive_weight_series.MEASURE],
        )
        self.assertEqual(derive_weight_series.DERIVATION_VERSION, "derive-weight-series@1")
        self.assertTrue(callable(derive_weight_series.decode_weight_series_body))
        self.assertTrue(callable(range_summary_contract.summarize_range))
        for name in ("valued_dates", "absent_dates", "complete"):
            self.assertIn(name, range_summary_contract.RangeSummary.__dataclass_fields__)
            self.assertRegex(spec, rf"`(?:range_summary\.)?{name}`")
        for name in ("measured", "partial"):
            self.assertIn(name, summary_contract.PRIMARY_STATES)
        for name in REPORTED_CONDITIONS:
            self.assertIn(name, summary_contract.REPORTED_CONDITIONS)
        for name in ("refresh-failed", "conflicted"):
            self.assertIn(name, summary_contract.PUBLICATION_CONDITIONS)
            self.assertIn(f"`{name}`", spec)

    def test_scope_map_row_does_not_contradict_contract(self) -> None:
        contract = load(CONTRACT_PATH)
        cells = scope_map_row()
        self.assertEqual(cells[1], "leaf")
        listed = set(re.findall(r"`([a-z0-9-]+)`", cells[-1]))
        self.assertEqual(listed, {item["scope"] for item in contract["dependencies"]})
        for word in NO_JUDGEMENT:
            self.assertIn(word, cells[4])


if __name__ == "__main__":
    unittest.main()
