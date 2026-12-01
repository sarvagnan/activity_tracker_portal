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
SCOPE = "compose-sleep-range"
CONTRACT_PATH = "governance/scopes/compose-sleep-range.1.json"
SPEC_PATH = "packs/compose-sleep-range-1.spec.md"
EFFECTS_PATH = "packs/compose-sleep-range-1.effects.json"
NAMED_FAILURES = [
    ("sleep-range-input-invalid", "invariant-refusal"),
    ("sleep-range-derivation-unsupported", "refusal"),
    ("sleep-range-invariant-violated", "invariant-refusal"),
]
DEPENDENCIES = [
    {"scope": "range-summary-contract", "version": "1"},
    {"scope": "derive-sleep-summary", "version": "1"},
    {"scope": "summary-contract", "version": "1"},
]
INPUTS = ["range_period", "daily_sleep_summaries", "publication_conditions"]
OUTPUTS = ["sleep_range", "sleep_range_failure"]
CALL_SHAPE = "`compose_sleep_range(*, period, days) -> SleepRange`"
MEASURE = ("sleep-summary", "sleep-session")
STAGE_CODES = (0, 1, 2, 3, 4, 5, 6, 7)


def load(path: str) -> dict:
    return json.loads((PROJECT_ROOT / path).read_text(encoding="utf-8"))


def spec_text() -> str:
    return (PROJECT_ROOT / SPEC_PATH).read_text(encoding="utf-8")


class ComposeSleepRangeContractTest(unittest.TestCase):
    def test_compose_sleep_range_contract_has_required_shape(self) -> None:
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
            oracle["executable_tests"], {"python": "tests/acceptance/test_compose_sleep_range_1.py"}
        )
        self.assertEqual(oracle["runner"], "tests/acceptance/run_compose_sleep_range_1.sh")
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
        failures = ", ".join(f'"{name}"' for name, _ in NAMED_FAILURES)
        self.assertIn(f"`FAILURES = ({failures})`", spec)
        self.assertIn('`COMPOSITION_VERSION = "compose-sleep-range@1"`', spec)
        self.assertIn("- `composition_version`: `COMPOSITION_VERSION`;", spec)
        self.assertIn(
            "`total`: the `SleepFigures` summed over every entry whose `figures` is not `None`, or `None`",
            spec,
        )
        for name in ("SleepFigures", "SleepDay", "SleepRange", "SleepRangeFailure"):
            self.assertIn(f"`{name}`", spec)
        self.assertIn("- `days`: one `SleepDay` per given `RangeDay`, ascending by date.", spec)
        self.assertIn("Processor versions are not checked.", spec)
        self.assertIn("`test_reprs_carry_no_dates_or_health_values`", spec)
        self.assertIn('`SUPPORTED_DERIVATION_VERSIONS = ("derive-sleep-summary@1",)`', spec)
        self.assertIn(
            "`STAGE_CODES = (" + ", ".join(str(code) for code in STAGE_CODES) + ")`", spec
        )
        self.assertIn(CALL_SHAPE, spec)
        self.assertIn("range_summary_contract.summarize_range", spec)
        for heading in ("## Decisions for the Operator", "## Freeze prerequisites", "## Residuals"):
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
        numbers = [int(n) for n in re.findall(r"^(\d+)\. \*\*", section, flags=re.MULTILINE)]
        self.assertTrue(numbers)
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))
        items = re.split(r"^\d+\. \*\*", section, flags=re.MULTILINE)[1:]
        for item in items:
            self.assertRegex(
                item,
                r"\*\*Recommended(, amended at Gate A on \d{4}-\d{2}-\d{2} after the "
                r"recommendation reviewers' takes)?:\*\*",
                item.splitlines()[0],
            )
            self.assertIn("Alternative", item, item.splitlines()[0])
        # A draft records recommendations only; the Operator's choices come at Gate A.
        for label in ("**Settled (", "Operator decision", "Operator's choice"):
            self.assertFalse(label in section, label)

    def test_vocabulary_agrees_with_published_units(self) -> None:
        from activity_tracker_portal import (
            derive_sleep_summary,
            range_summary_contract,
            summary_contract,
        )

        spec = spec_text()
        measure, record_type = MEASURE
        self.assertIn(record_type, summary_contract.MEASURES[measure])
        self.assertEqual((derive_sleep_summary.MEASURE, derive_sleep_summary.RECORD_TYPE), MEASURE)
        self.assertIn(f'`MEASURE = "{measure}"`', spec)
        self.assertIn(f'`RECORD_TYPE = "{record_type}"`', spec)
        self.assertEqual(derive_sleep_summary.DERIVATION_VERSION, "derive-sleep-summary@1")
        codes = (
            derive_sleep_summary.ASLEEP_CODES
            + derive_sleep_summary.AWAKE_CODES
            + derive_sleep_summary.UNCLASSIFIED_CODES
        )
        self.assertEqual(tuple(sorted(codes)), STAGE_CODES)
        for name in summary_contract.PRIMARY_STATES:
            self.assertIn(name, range_summary_contract.PRIMARY_STATES)
        for name in (
            "measured",
            "partial",
            "refresh-failed",
            "conflicted",
            "newer-evidence-pending",
        ):
            self.assertIn(f"`{name}`", spec)
        for name in ("range-period-invalid", "range-input-invalid"):
            self.assertIn(name, range_summary_contract.FAILURES)
            self.assertIn(f"`{name}`", spec)

    def test_failure_boundary_design_is_documented(self) -> None:
        spec = spec_text()
        section = spec.split("### R14 — ", 1)[1].split("\n## ", 1)[0]
        for phrase in (
            "Phase one",
            "Phase two",
            "KeyboardInterrupt",
            "SystemExit",
            "GeneratorExit",
            "ExceptionGroup",
            "BaseExceptionGroup",
            "args == (failure,)",
            'vars(failure) == {"failure": failure}',
            "__cause__",
            "__context__",
            "never inspects",
            "capture_locals=True",
        ):
            self.assertIn(phrase, section)

    def test_gate_a_amendments_are_recorded(self) -> None:
        spec = spec_text()
        contract = load(CONTRACT_PATH)
        # Every amendment note uses the one recorded wording.
        for note in re.findall(r"amended at Gate A[^.;:]*", spec):
            self.assertTrue(
                note.startswith(
                    "amended at Gate A on 2026-12-01 after the recommendation reviewers' takes"
                ),
                note,
            )
        # No wall-clock limit is pinned, and no private summary_contract helper is relied on.
        scale = spec.split("### R13 — ", 1)[1].split("\n### ", 1)[0]
        self.assertIn("asserts no duration", scale)
        self.assertNotIn("_load_object", spec)
        # refresh-summary-state never calls a compose unit.
        caller = next(
            item for item in contract["inputs"] if item["name"] == "daily_sleep_summaries"
        )["description"]
        self.assertIn("portal-state-presentation", caller)
        self.assertIn("refresh-summary-state never calls this unit", caller)

    def test_scope_map_row_does_not_contradict_contract(self) -> None:
        contract = load(CONTRACT_PATH)
        scope_map = (PROJECT_ROOT / "docs/governance/scope-map.md").read_text(encoding="utf-8")
        row = next(line for line in scope_map.splitlines() if line.startswith(f"| `{SCOPE}` |"))
        cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
        self.assertEqual(cells[1], "leaf")
        listed = set(re.findall(r"`([a-z0-9-]+)`", cells[-1]))
        self.assertEqual(listed, {item["scope"] for item in contract["dependencies"]})
        self.assertIn("double-counting", cells[2])
        for phrase in ("awake or out-of-bed", "unclassified", "session count", "overlap"):
            self.assertIn(phrase, cells[4])


if __name__ == "__main__":
    unittest.main()
