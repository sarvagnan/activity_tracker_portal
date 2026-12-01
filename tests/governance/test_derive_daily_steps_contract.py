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
SCOPE = "derive-daily-steps"
CONTRACT_PATH = "governance/scopes/derive-daily-steps.1.json"
SPEC_PATH = "packs/derive-daily-steps-1.spec.md"
EFFECTS_PATH = "packs/derive-daily-steps-1.effects.json"
PREFIX = "daily-steps"
# The failure convention all four derive units share since Gate A, then this unit's own.
SHARED_FAILURES = [
    (f"{PREFIX}-input-invalid", "invariant-refusal"),
    (f"{PREFIX}-processor-unsupported", "refusal"),
    (f"{PREFIX}-evidence-pending", "retryable"),
    (f"{PREFIX}-invariant-violated", "invariant-refusal"),
]
NAMED_FAILURES = SHARED_FAILURES + [("daily-steps-total-out-of-range", "refusal")]
DEPENDENCIES = [
    {"scope": "summary-contract", "version": "1"},
    {"scope": "interpret-steps", "version": "1"},
]
INPUTS = [
    "local_date",
    "processor_version",
    "steps_evidence",
    "source_selection_policies",
    "watermark_positions",
]
OUTPUTS = ["daily_steps_summary", "evidence_window", "daily_steps_failure"]
CALL_SHAPE = "derive_daily_steps(*, local_date, processor_version, evidence, policies, positions)"
WINDOW_HELPER = "`evidence_window(*, local_date, evidence) -> tuple[date, date]`"
SETTLED_MARKERS = {"Operator, 2026-11-28", "reconciled across the four derive units at Gate A"}
# Reported conditions summary-contract@1 reserved; this unit reports exactly these and defines none.
SUMMARY_CONTRACT_CONDITIONS = ("selection-unresolved", "unallocatable-interval")


def load(path: str) -> dict:
    return json.loads((PROJECT_ROOT / path).read_text(encoding="utf-8"))


class DeriveDailyStepsContractTest(unittest.TestCase):
    def test_derive_daily_steps_contract_has_required_shape(self) -> None:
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
            oracle["executable_tests"], {"python": "tests/acceptance/test_derive_daily_steps_1.py"}
        )
        self.assertEqual(oracle["runner"], "tests/acceptance/run_derive_daily_steps_1.sh")
        self.assertEqual(oracle["languages"], ["python"])
        self.assertTrue((PROJECT_ROOT / oracle["specification"]).is_file(), oracle["specification"])

    def test_effects_declaration_is_empty(self) -> None:
        self.assertEqual(load(EFFECTS_PATH), {"effects_format": 1, "effects": []})

    def test_failures_and_interface_are_documented(self) -> None:
        spec = (PROJECT_ROOT / SPEC_PATH).read_text(encoding="utf-8")
        self.assertIn("**Status:**", spec)
        for name, _ in NAMED_FAILURES:
            self.assertRegex(name, r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
            self.assertIn(f"`{name}`", spec)
        failures = ", ".join(f'"{name}"' for name, _ in NAMED_FAILURES)
        self.assertIn(f"`FAILURES = ({failures})`", spec)
        self.assertIn('`DERIVATION_VERSION = "derive-daily-steps@1"`', spec)
        self.assertIn('`MEASURE = "daily-steps"`', spec)
        self.assertIn('`RECORD_TYPE = "steps"`', spec)
        self.assertIn(CALL_SHAPE, spec)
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
            names.extend(re.findall(r"`(test_[a-z0-9_]+)`", cast(str, line)))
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
            self.assertTrue(
                "**Recommended:**" in item or "**Settled (" in item, item.splitlines()[0]
            )
            self.assertIn("Alternative", item, item.splitlines()[0])
        for marker in re.findall(r"\*\*Settled \(([^)]*)\):\*\*", section):
            self.assertIn(marker, SETTLED_MARKERS)

    def test_shared_derive_conventions_are_documented(self) -> None:
        contract = load(CONTRACT_PATH)
        spec = (PROJECT_ROOT / SPEC_PATH).read_text(encoding="utf-8")
        self.assertEqual(NAMED_FAILURES[: len(SHARED_FAILURES)], SHARED_FAILURES)
        self.assertEqual([item["name"] for item in contract["inputs"]], INPUTS)
        self.assertIn("evidence_window", [item["name"] for item in contract["outputs"]])
        self.assertIn(CALL_SHAPE, spec)
        self.assertIn(WINDOW_HELPER, spec)
        self.assertRegex(spec, r"`WINDOW_DAYS = \d+`")
        for name in (
            "test_unsettled_record_is_evidence_pending",
            "test_unmodeled_outcome_is_unresolved",
            "test_refused_positions_are_input_invalid",
            "test_upstream_defect_is_invariant_violated",
            "test_origin_count_ignores_records_without_a_usable_revision",
        ):
            self.assertIn(f"`{name}`", spec)

    def test_condition_and_measure_names_are_summary_contract_names(self) -> None:
        from activity_tracker_portal import interpret_steps, summary_contract

        spec = (PROJECT_ROOT / SPEC_PATH).read_text(encoding="utf-8")
        for name in SUMMARY_CONTRACT_CONDITIONS:
            self.assertIn(name, summary_contract.REPORTED_CONDITIONS)
            self.assertIn(f"`{name}`", spec)
        for standing in summary_contract.STANDINGS:
            self.assertIn(f"`{standing}`", spec)
        self.assertIn("steps", summary_contract.MEASURES["daily-steps"])
        self.assertEqual(interpret_steps.PROCESSOR.processor_version, "interpret-steps@1")
        self.assertEqual(interpret_steps.PROCESSOR.record_type, "steps")

    def test_scope_map_row_does_not_contradict_contract(self) -> None:
        contract = load(CONTRACT_PATH)
        scope_map = (PROJECT_ROOT / "docs/governance/scope-map.md").read_text(encoding="utf-8")
        row = next(line for line in scope_map.splitlines() if line.startswith(f"| `{SCOPE}` |"))
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        self.assertEqual(cells[1], "leaf")
        listed = set(re.findall(r"`([a-z0-9-]+)`", cells[-1]))
        self.assertEqual(listed, {item["scope"] for item in contract["dependencies"]})


if __name__ == "__main__":
    unittest.main()
