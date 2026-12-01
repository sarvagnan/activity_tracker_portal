from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import codecheck.cli
from codecheck.cli import main
from codecheck.report import write_json_report, write_junit_report
from codecheck.runner import run_pipeline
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

    def test_cli_rejects_report_symlink_leaf_and_parent_before_pipeline(self) -> None:
        root = make_git_repository(self.tmp_path / "repo")
        config = _config(root)
        (root / ".results").mkdir()
        target = root / ".results/actual.json"
        target.write_text("original\n", encoding="utf-8")
        (root / ".results/latest.json").symlink_to("actual.json")
        (root / ".results/alias").symlink_to(".", target_is_directory=True)
        for option in ("--json-report", "--junit-report"):
            for name in (".results/latest.json", ".results/alias/actual.json"):
                with self.subTest(option=option, name=name):
                    with patch.object(codecheck.cli, "run_pipeline") as run:
                        self.assertEqual(main(["check", "--config", str(config), option, name]), 2)
                    run.assert_not_called()
                    self.assertEqual(target.read_text(), "original\n")

    def test_cli_rejects_colliding_reports_before_pipeline(self) -> None:
        root = make_git_repository(self.tmp_path / "repo")
        config = _config(root)
        (root / ".results").mkdir()
        target = root / ".results/out"
        target.write_text("original\n", encoding="utf-8")
        (root / ".results/alias").hardlink_to(target)
        for junit in (".results/../.results/out", ".results/alias"):
            with self.subTest(junit=junit):
                with patch.object(codecheck.cli, "run_pipeline") as run:
                    self.assertEqual(
                        main(
                            [
                                "check",
                                "--config",
                                str(config),
                                "--json-report",
                                ".results/out",
                                "--junit-report",
                                junit,
                            ]
                        ),
                        2,
                    )
                run.assert_not_called()
                self.assertEqual(target.read_text(), "original\n")

    def test_report_leaf_swapped_to_tracked_symlink_during_step(self) -> None:
        for option in ("--json-report", "--junit-report"):
            with self.subTest(option=option):
                root = make_git_repository(self.tmp_path / option.removeprefix("--"))
                config = _config(root)
                text = config.read_text().replace(
                    "print('ok')",
                    "from pathlib import Path; Path('.results/out').symlink_to('../source.txt')",
                )
                config.write_text(text)
                self.assertEqual(
                    main(["check", "--config", str(config), option, ".results/out"]), 0
                )
                self.assertEqual((root / "source.txt").read_text(), "original\n")
                self.assertFalse((root / ".results/out").is_symlink())

    def test_report_parent_swapped_to_tracked_directory_during_step(self) -> None:
        for option in ("--json-report", "--junit-report"):
            with self.subTest(option=option):
                root = make_git_repository(self.tmp_path / option.removeprefix("--"))
                config = _config(root)
                tracked = root / "tracked"
                tracked.mkdir()
                (tracked / "out").write_text("original\n")
                subprocess.run(["git", "-C", str(root), "add", "tracked"], check=True)
                config.write_text(
                    config.read_text().replace(
                        "print('ok')",
                        "from pathlib import Path; Path('.results').rename('.results-old'); "
                        "Path('.results').symlink_to('tracked', target_is_directory=True)",
                    )
                )
                self.assertEqual(
                    main(["check", "--config", str(config), option, ".results/out"]), 2
                )
                self.assertEqual((tracked / "out").read_text(), "original\n")

    def test_report_parent_swapped_after_last_validation_cannot_redirect_write(self) -> None:
        from codecheck.report import ReportDestination

        root = make_git_repository(self.tmp_path / "repo")
        config = _config(root)
        (root / "tracked").mkdir()
        (root / "tracked/out").write_text("original\n")
        subprocess.run(["git", "-C", str(root), "add", "tracked"], check=True)
        verify = ReportDestination.verify
        calls = 0

        def swap_after_validation(destination: ReportDestination) -> None:
            nonlocal calls
            verify(destination)
            calls += 1
            if calls == 2:
                (root / ".results").rename(root / ".results-old")
                (root / ".results").symlink_to("tracked", target_is_directory=True)

        with patch.object(ReportDestination, "verify", swap_after_validation):
            self.assertEqual(
                main(
                    [
                        "check",
                        "--config",
                        str(config),
                        "--json-report",
                        ".results/out",
                    ]
                ),
                2,
            )
        self.assertEqual((root / "tracked/out").read_text(), "original\n")
        self.assertTrue((root / ".results-old/out").is_file())

    def test_cli_checks_repository_again_after_either_report_write(self) -> None:
        for option, name, writer in (
            ("--json-report", "write_json_report", write_json_report),
            ("--junit-report", "write_junit_report", write_junit_report),
        ):
            with self.subTest(option=option):
                root = make_git_repository(self.tmp_path / name)
                config = _config(root)

                def changed_after_write(result, destination, writer=writer, root=root):
                    writer(result, destination)
                    (root / "source.txt").write_text("changed during report write\n")

                with patch.object(codecheck.cli, name, changed_after_write):
                    self.assertEqual(
                        main(
                            [
                                "check",
                                "--config",
                                str(config),
                                option,
                                ".results/out",
                            ]
                        ),
                        2,
                    )

    def test_cli_detects_change_between_pipeline_snapshot_and_report_snapshot(self) -> None:
        root = make_git_repository(self.tmp_path / "repo")
        config = _config(root)

        def change_after_pipeline(*args, **kwargs):
            result = run_pipeline(*args, **kwargs)
            (root / "source.txt").write_text("changed after final pipeline snapshot\n")
            return result

        with patch.object(codecheck.cli, "run_pipeline", change_after_pipeline):
            self.assertEqual(
                main(["check", "--config", str(config), "--json-report", ".results/out"]), 2
            )

    def test_cli_rejects_reports_outside_repository(self) -> None:
        root = make_git_repository(self.tmp_path / "repo")
        config = _config(root)
        for option in ("--json-report", "--junit-report"):
            with self.subTest(option=option):
                self.assertEqual(
                    main(
                        [
                            "check",
                            "--config",
                            str(config),
                            option,
                            str(self.tmp_path / "outside"),
                        ]
                    ),
                    2,
                )
        self.assertFalse((self.tmp_path / "outside").exists())

    def test_cli_unknown_pipeline_is_configuration_error(self) -> None:
        tmp_path = self.tmp_path
        root = make_git_repository(tmp_path / "repo")
        config = _config(root)

        assert main(["missing", "--config", str(config)]) == 2

    def test_ignored_only_parent_move_after_replace_fails_delivery(self) -> None:
        for option in ("--json-report", "--junit-report"):
            with self.subTest(option=option):
                root = make_git_repository(self.tmp_path / option.removeprefix("--"))
                config = _config(root)
                (root / ".gitignore").write_text(".results*/\n", encoding="utf-8")
                replace = os.replace

                def move_after_replace(*args, root=root, replace=replace, **kwargs):
                    replace(*args, **kwargs)
                    (root / ".results").rename(root / ".results-moved")
                    (root / ".results").mkdir()

                with patch("codecheck.report.os.replace", move_after_replace):
                    self.assertEqual(
                        main(["check", "--config", str(config), option, ".results/out"]), 2
                    )
                self.assertFalse((root / ".results/out").exists())
                self.assertTrue((root / ".results-moved/out").is_file())

    def test_report_leaf_replaced_after_publication_fails_delivery(self) -> None:
        root = make_git_repository(self.tmp_path / "repo")
        config = _config(root)
        replace = os.replace

        def replace_published_file(*args, **kwargs):
            replace(*args, **kwargs)
            (root / ".results/out").unlink()
            (root / ".results/out").write_text("different file\n", encoding="utf-8")

        with patch("codecheck.report.os.replace", replace_published_file):
            self.assertEqual(
                main(["check", "--config", str(config), "--json-report", ".results/out"]), 2
            )
