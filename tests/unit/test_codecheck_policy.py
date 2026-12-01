from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from codecheck.policy import validate_standard_contract


def _manifest(tmp_path: Path, check_includes: str = 'includes = ["check-all"]') -> Path:
    path = tmp_path / ".codecheck.toml"
    path.write_text(
        f"""
version = 1
[pipelines.fix]
read_only = false
[[pipelines.fix.steps]]
id = "format"
command = ["format"]
[pipelines.check-fast]
read_only = true
[[pipelines.check-fast.steps]]
id = "fast"
command = ["fast"]
[pipelines.check-all]
read_only = true
includes = ["check-fast"]
[[pipelines.check-all.steps]]
id = "full"
command = ["full"]
[pipelines.check]
read_only = true
{check_includes}
[[pipelines.check.steps]]
id = "final"
command = ["final"]
""",
        encoding="utf-8",
    )
    return path


class CodecheckTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp_path = Path(temporary.name).resolve()

    def test_standard_contract_accepts_check_all_plus_extra_gate(self) -> None:
        tmp_path = self.tmp_path
        assert validate_standard_contract(_manifest(tmp_path)) == []

    def test_standard_contract_requires_check_to_contain_check_all(self) -> None:
        tmp_path = self.tmp_path
        errors = validate_standard_contract(_manifest(tmp_path, check_includes=""))

        assert errors == ["check must contain every check-all step in the same order"]
