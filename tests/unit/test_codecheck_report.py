from __future__ import annotations

import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from dataclasses import replace
from pathlib import Path

from codecheck.model import RunResult, StepResult
from codecheck.report import write_json_report, write_junit_report


def _result() -> RunResult:
    return RunResult(
        runner_version="test",
        pipeline="check",
        read_only=True,
        success=False,
        started_at="2026-01-01T00:00:00+00:00",
        duration_seconds=1.25,
        steps=(StepResult("lint", ("lint", "."), "failed", 1, 1.0, "bad\n"),),
        changed_paths=("modified: source.py",),
        source_digest_before="before",
        source_digest_after="after",
    )


class CodecheckTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp_path = Path(temporary.name).resolve()

    def test_json_report_contains_evidence_fields(self) -> None:
        tmp_path = self.tmp_path
        path = tmp_path / "nested" / "result.json"

        write_json_report(_result(), path)

        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["schema_version"] == 1
        assert payload["runner_version"] == "test"
        assert payload["source_digest_before"] == "before"
        assert payload["steps"][0]["status"] == "failed"

    def test_junit_report_exposes_command_and_guard_failure(self) -> None:
        tmp_path = self.tmp_path
        path = tmp_path / "result.xml"

        write_junit_report(_result(), path)

        suite = ET.parse(path).getroot()
        assert suite.attrib["tests"] == "2"
        assert suite.attrib["failures"] == "2"
        assert suite.find("./testcase[@name='lint']/failure") is not None
        assert suite.find("./testcase[@name='read-only guard']/failure") is not None

    def test_junit_sanitizes_coloured_output_and_all_dynamic_text(self) -> None:
        text = "\x1b[31mfailed\x1b[0m\x00\x0b\ud800\ufffe\uffff"
        result = replace(
            _result(),
            pipeline=text,
            runner_version=text,
            started_at=text,
            source_digest_before=text,
            changed_paths=(text,),
            steps=(
                StepResult(text, ("tool", text), "failed", 1, 1.0, text),
                StepResult("skipped", (text,), "skipped", None, 0.0, text),
            ),
        )
        path = self.tmp_path / "coloured.xml"
        write_junit_report(result, path)
        suite = ET.parse(path).getroot()
        cleaned = "\ufffd[31mfailed\ufffd[0m" + "\ufffd" * 5
        self.assertEqual(suite.attrib["name"], "codecheck." + cleaned)
        self.assertEqual(suite.attrib["timestamp"], cleaned)
        property_element = suite.find("./properties/property")
        assert property_element is not None
        self.assertEqual(property_element.attrib["value"], cleaned)
        cases = suite.findall("testcase")
        self.assertEqual(cases[0].attrib["name"], cleaned)
        self.assertEqual(cases[0].findtext("failure"), cleaned)
        self.assertEqual(cases[0].findtext("system-out"), cleaned)
        command = cases[0].find("./properties/property")
        skipped = cases[1].find("skipped")
        assert command is not None and skipped is not None
        self.assertIn(cleaned, command.attrib["value"])
        self.assertEqual(skipped.attrib["message"], cleaned)
        self.assertEqual(cases[2].findtext("failure"), cleaned)

    def test_direct_writers_accept_both_macos_temporary_path_spellings(self) -> None:
        with tempfile.TemporaryDirectory(dir="/tmp") as temporary:
            resolved = Path(temporary).resolve()
            spellings = [Path(temporary), resolved]
            if Path("/private/tmp").is_dir():
                spellings = [Path("/tmp") / resolved.name, Path("/private/tmp") / resolved.name]
            for directory in spellings:
                for writer, name in (
                    (write_json_report, "result.json"),
                    (write_junit_report, "result.xml"),
                ):
                    with self.subTest(directory=directory, writer=writer.__name__):
                        path = directory / name
                        writer(_result(), path)
                        self.assertTrue(path.is_file())
                        if name.endswith("json"):
                            self.assertEqual(json.loads(path.read_text())["schema_version"], 1)
                        else:
                            self.assertEqual(ET.parse(path).getroot().tag, "testsuite")
                        path.unlink()
