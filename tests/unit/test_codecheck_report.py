from __future__ import annotations

import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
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
