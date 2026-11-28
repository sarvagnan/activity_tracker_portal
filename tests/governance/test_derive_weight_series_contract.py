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
SCOPE = "derive-weight-series"
CONTRACT_PATH = "governance/scopes/derive-weight-series.1.json"
SPEC_PATH = "packs/derive-weight-series-1.spec.md"
EFFECTS_PATH = "packs/derive-weight-series-1.effects.json"
NAMED_FAILURES = [
    ("weight-series-input-invalid", "invariant-refusal"),
    ("weight-evidence-unsettled", "refusal"),
    ("weight-processor-unsupported", "refusal"),
]
DEPENDENCIES = [
    {"scope": "summary-contract", "version": "1"},
    {"scope": "duplicate-observation-contract", "version": "1"},
    {"scope": "interpret-weight", "version": "1"},
]
INPUTS = ["summary_date", "processor_version", "weight_evidence", "source_selection_policies", "watermark_positions"]
OUTPUTS = ["weight_series_summary", "weight_series_body", "decoded_weight_series_body", "weight_series_failure"]
# summary-contract@1 names this derivation reports; it uses them, never redefines them.
REPORTED_CONDITIONS = ("duplicate-grouped", "equal-time-conflict", "selection-unresolved")
STANDINGS = ("contributing", "unresolved", "in-conflict", "policy-pending", "failed", "quarantined")


def load(path: str) -> dict:
    return json.loads((PROJECT_ROOT / path).read_text(encoding="utf-8"))


class DeriveWeightSeriesContractTest(unittest.TestCase):
    def test_derive_weight_series_contract_has_required_shape(self) -> None:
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
        self.assertEqual([(item["name"], item["outcome"]) for item in contract["named_failures"]], NAMED_FAILURES)
        self.assertEqual(contract["observable_effects"], [])
        self.assertEqual(contract["dependencies"], DEPENDENCIES)
        self.assertEqual(set(contract["authority"]), {"owns", "does_not_own"})
        self.assertTrue(contract["authority"]["owns"])
        self.assertTrue(contract["authority"]["does_not_own"])
        oracle = contract["acceptance_oracle"]
        self.assertNotIn("freeze_state", oracle)
        self.assertEqual(oracle["specification"], SPEC_PATH)
        self.assertEqual(oracle["executable_tests"], {"python": "tests/acceptance/test_derive_weight_series_1.py"})
        self.assertEqual(oracle["runner"], "tests/acceptance/run_derive_weight_series_1.sh")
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
        self.assertIn('`DERIVATION_VERSION = "derive-weight-series@1"`', spec)
        self.assertIn('`MEASURE = "weight-series"`', spec)
        self.assertIn('`RECORD_TYPE = "weight"`', spec)
        self.assertIn('`PROCESSOR_VERSION = "interpret-weight@1"`', spec)
        self.assertIn("`WINDOW_DAYS = 2`", spec)
        failures = ", ".join(f'"{name}"' for name, _ in NAMED_FAILURES)
        self.assertIn(f"`FAILURES = ({failures})`", spec)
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
            line = next((ln for ln in section.splitlines() if ln.startswith("Proposed tests: ")), None)
            self.assertIsNotNone(line, section.splitlines()[0])
            names.extend(re.findall(r"`(test_[a-z0-9_]+)`", line))
        self.assertEqual(len(names), len(set(names)))
        self.assertIn(f"{len(names)} tests, one per proposed name", spec)

    def test_names_come_from_published_units(self) -> None:
        from activity_tracker_portal import interpret_weight, summary_contract

        spec = (PROJECT_ROOT / SPEC_PATH).read_text(encoding="utf-8")
        self.assertIn("weight", summary_contract.MEASURES["weight-series"])
        self.assertEqual(interpret_weight.PROCESSOR.processor_version, "interpret-weight@1")
        for name in REPORTED_CONDITIONS:
            self.assertIn(name, summary_contract.REPORTED_CONDITIONS)
            self.assertIn(f"`{name}`", spec)
        self.assertEqual(tuple(summary_contract.STANDINGS), STANDINGS)
        for standing in STANDINGS:
            self.assertIn(f"`{standing}`", spec)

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
