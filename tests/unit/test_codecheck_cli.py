from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from codecheck.cli import main
from codecheck_test_support import make_git_repository


def _config(root: Path) -> Path:
    path = root / ".codecheck.toml"
    path.write_text(
        f"""
version = 1
[pipelines.check]
read_only = true
[[pipelines.check.steps]]
id = "pass"
command = ["{sys.executable}", "-c", "print('ok')"]
""",
        encoding="utf-8",
    )
    return path


class CodecheckTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp_path = Path(temporary.name).resolve()

    def test_cli_writes_ignored_reports(self) -> None:
        tmp_path = self.tmp_path
        root = make_git_repository(tmp_path / "repo")
        config = _config(root)

        exit_code = main(
            [
                "check",
                "--config",
                str(config),
                "--json-report",
                ".results/result.json",
                "--junit-report",
                ".results/result.xml",
            ]
        )

        assert exit_code == 0
        assert (root / ".results" / "result.json").is_file()
        assert (root / ".results" / "result.xml").is_file()

    def test_cli_rejects_report_that_would_modify_source_state(self) -> None:
        tmp_path = self.tmp_path
        root = make_git_repository(tmp_path / "repo")
        config = _config(root)

        exit_code = main(["check", "--config", str(config), "--json-report", "result.json"])

        assert exit_code == 2
        assert not (root / "result.json").exists()

    def test_cli_rejects_ignored_tracked_report_destinations(self) -> None:
        root = make_git_repository(self.tmp_path / "repo")
        config = _config(root)
        (root / ".gitignore").write_text(".results/\nsource.txt\n", encoding="utf-8")

        for report_option in ("--json-report", "--junit-report"):
            with self.subTest(report_option=report_option):
                self.assertEqual(
                    main(["check", "--config", str(config), report_option, "source.txt"]), 2
                )
                self.assertEqual((root / "source.txt").read_text(), "original\n")

    def test_cli_rejects_tracked_symlink_report_to_external_file(self) -> None:
        root = make_git_repository(self.tmp_path / "repo")
        config = _config(root)
        external = self.tmp_path / "external.json"
        external.write_text("original\n", encoding="utf-8")
        (root / "report.json").symlink_to(external)
        subprocess.run(["git", "-C", str(root), "add", "report.json"], check=True)
        (root / ".gitignore").write_text(".results/\nreport.json\n", encoding="utf-8")

        self.assertEqual(
            main(["check", "--config", str(config), "--json-report", "report.json"]), 2
        )
        self.assertEqual(external.read_text(), "original\n")

    def test_cli_unknown_pipeline_is_configuration_error(self) -> None:
        tmp_path = self.tmp_path
        root = make_git_repository(tmp_path / "repo")
        config = _config(root)

        assert main(["missing", "--config", str(config)]) == 2
