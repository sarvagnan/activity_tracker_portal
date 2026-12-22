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
SCOPE = "refresh-summary-state"
# Raised only when nothing could be written; each is the store's own failure, passed through.
NAMED_FAILURES = [
    ("processor-generation-unknown", "invariant-refusal"),
    ("summary-target-invalid", "invariant-refusal"),
    ("summary-request-invalid", "invariant-refusal"),
    ("summary-refresh-job-unknown", "invariant-refusal"),
    ("timestamp-invalid", "invariant-refusal"),
    ("store-busy", "retryable"),
    ("storage-reserve-exhausted", "retryable"),
]
DEPENDENCIES = [
    {"scope": "operational-store", "version": "6"},
    {"scope": "summary-contract", "version": "1"},
    {"scope": "derive-daily-steps", "version": "1"},
    {"scope": "derive-heart-rate-summary", "version": "1"},
    {"scope": "derive-sleep-summary", "version": "1"},
    {"scope": "derive-weight-series", "version": "1"},
]
EFFECTS = [
    "summary-refresh-request-write",
    "summary-candidate-write",
    "summary-refresh-failure-write",
]
DERIVE_UNITS = DEPENDENCIES[2:]
# Recorded job-failure reasons are outputs, not named failures: the job, not the call, fails.
OWN_TRANSIENT_REASONS = (
    "summary-position-pending",
    "summary-watermark-invalid",
    "refresh-unexpected-failure",
)
OWN_DETERMINISTIC_REASONS = (
    "summary-measure-unknown",
    "summary-entry-invalid",
    "summary-contributor-invalid",
)


def load(path: str) -> dict:
    return json.loads((PROJECT_ROOT / path).read_text(encoding="utf-8"))


class RefreshSummaryStateContractTest(unittest.TestCase):
    def test_refresh_summary_state_contract_has_required_shape(self) -> None:
        contract = load("governance/scopes/refresh-summary-state.1.json")

        self.assertEqual(set(contract), REQUIRED_KEYS)
        self.assertEqual(contract["contract_schema"], 1)
        self.assertEqual(contract["scope"], SCOPE)
        self.assertEqual(contract["version"], "1")
        self.assertEqual(contract["kind"], "integration")
        self.assertTrue(contract["purpose"])
        self.assertTrue(contract["inputs"])
        self.assertLessEqual(
            {item["mode"] for item in contract["inputs"]}, {"pure", "effectful", "volatile"}
        )
        input_names = [item["name"] for item in contract["inputs"]]
        self.assertEqual(len(input_names), len(set(input_names)))
        self.assertTrue(contract["outputs"])
        output_names = [item["name"] for item in contract["outputs"]]
        self.assertEqual(len(output_names), len(set(output_names)))
        for failure in contract["named_failures"]:
            self.assertEqual(set(failure), {"name", "outcome"})
        self.assertEqual(
            [(item["name"], item["outcome"]) for item in contract["named_failures"]], NAMED_FAILURES
        )
        for effect in contract["observable_effects"]:
            self.assertEqual(set(effect), {"name", "description"})
        self.assertEqual([effect["name"] for effect in contract["observable_effects"]], EFFECTS)
        self.assertEqual(contract["dependencies"], DEPENDENCIES)
        self.assertEqual(set(contract["authority"]), {"owns", "does_not_own"})
        self.assertTrue(contract["authority"]["owns"])
        self.assertTrue(contract["authority"]["does_not_own"])
        oracle = contract["acceptance_oracle"]
        self.assertNotIn("freeze_state", oracle)
        self.assertEqual(oracle["specification"], "packs/refresh-summary-state-1.spec.md")
        self.assertEqual(
            oracle["executable_tests"],
            {"python": "tests/acceptance/test_refresh_summary_state_1.py"},
        )
        self.assertEqual(oracle["runner"], "tests/acceptance/run_refresh_summary_state_1.sh")
        self.assertEqual(oracle["languages"], ["python"])
        self.assertTrue((PROJECT_ROOT / oracle["specification"]).is_file(), oracle["specification"])

    def test_effects_declaration_matches_contract(self) -> None:
        contract = load("governance/scopes/refresh-summary-state.1.json")
        effects = load("packs/refresh-summary-state-1.effects.json")
        self.assertEqual(set(effects), {"effects_format", "effects"})
        self.assertEqual(effects["effects_format"], 1)
        self.assertEqual(
            [effect["name"] for effect in effects["effects"]],
            [effect["name"] for effect in contract["observable_effects"]],
        )
        for effect in effects["effects"]:
            self.assertEqual(set(effect), {"kind", "name", "system", "outcome", "detail"})
            self.assertEqual(effect["kind"], "action")
            self.assertEqual(effect["outcome"], "confirmed")
            self.assertIn("operational-store@6", effect["system"])

    def test_failure_reasons_are_declared_once(self) -> None:
        contract = load("governance/scopes/refresh-summary-state.1.json")
        outputs = {item["name"]: item["description"] for item in contract["outputs"]}
        spec = (PROJECT_ROOT / "packs/refresh-summary-state-1.spec.md").read_text(encoding="utf-8")
        named = {name for name, _ in NAMED_FAILURES}
        for reason in (*OWN_TRANSIENT_REASONS, *OWN_DETERMINISTIC_REASONS):
            self.assertNotIn(reason, named)
            self.assertIn(f"`{reason}`", spec)
        pending = {
            failure["name"]
            for unit in DERIVE_UNITS
            for failure in load(f"governance/scopes/{unit['scope']}.{unit['version']}.json")[
                "named_failures"
            ]
            if failure["name"].endswith("-evidence-pending")
        }
        self.assertEqual(len(pending), len(DERIVE_UNITS))
        self.assertEqual(
            self.reasons(outputs["scheduled_retry"]), pending | set(OWN_TRANSIENT_REASONS)
        )
        self.assertEqual(self.reasons(outputs["failed_job"]), set(OWN_DETERMINISTIC_REASONS))

    def reasons(self, description: str) -> set[str]:
        listed = description.split("one of", 1)[1]
        return set(re.findall(r"\b[a-z0-9]+(?:-[a-z0-9]+)+\b", listed))


if __name__ == "__main__":
    unittest.main()
