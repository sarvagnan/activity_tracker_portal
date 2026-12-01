"""Exercise Git-driven checker coverage against exclusion and configuration attacks."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.governance.test_lint_exclusions import assert_checker_coverage
from tools import python_check


class PythonCheckTest(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        subprocess.run(["git", "init", "--quiet", str(self.root)], check=True)
        (self.root / "tools").mkdir()
        shutil.copyfile(python_check.__file__, self.root / "tools/python_check.py")
        self.config = "[tool.codecheck-python]\nbound-exclusions = []\n"
        (self.root / "pyproject.toml").write_text(self.config, encoding="utf-8")

    def run_checker(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "tools/python_check.py", *arguments, "--color", "never"],
            cwd=self.root,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    def assert_bad_file_is_checked(self, relative: str) -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('import os\nvalue:int = "bad"\n', encoding="utf-8")
        for arguments, pattern in (
            (("ruff", "check", "--show-files"), None),
            (("ruff", "format", "--check", "--verbose"), r"format_path; path=(.*)"),
            (
                ("ty", "check", "--error-on-warning", "-vv", "--no-progress"),
                r"Checking file '(.*)'",
            ),
        ):
            with self.subTest(arguments=arguments):
                result = self.run_checker(*arguments)
                self.assertIn(result.returncode, (0, 1), result.stdout)
                names = (
                    re.findall(pattern, result.stdout) if pattern else result.stdout.splitlines()
                )
                self.assertIn(str(path), names, result.stdout)
        for arguments in (
            ("ruff", "check"),
            ("ruff", "format", "--check"),
            ("ty", "check", "--error-on-warning"),
        ):
            with self.subTest(arguments=arguments):
                result = self.run_checker(*arguments)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(relative, result.stdout)

    def test_empty_exemptions_still_check_and_format_python(self) -> None:
        self.assert_bad_file_is_checked("tools/bad.py")

    def test_tracked_python_under_ignored_directory_is_checked(self) -> None:
        (self.root / ".gitignore").write_text("build/\n", encoding="utf-8")
        path = self.root / "tools/build/bad.py"
        path.parent.mkdir(parents=True)
        path.write_text("# tracked before the probe\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.root), "add", "--force", str(path)], check=True)
        self.assert_bad_file_is_checked("tools/build/bad.py")

    def test_directory_local_ruff_configs_cannot_narrow_coverage(self) -> None:
        for name, prefix in (
            ("ruff.toml", ""),
            (".ruff.toml", ""),
            ("pyproject.toml", "[tool.ruff]\n"),
        ):
            with self.subTest(config=name):
                local = self.root / "tools" / name
                local.write_text(prefix + 'exclude = ["*.py"]\n', encoding="utf-8")
                try:
                    self.assert_bad_file_is_checked("tools/bad.py")
                finally:
                    local.unlink()

    def test_project_fix_settings_cannot_rewrite_or_hide_in_checks(self) -> None:
        source = "try:\n    pass\nexcept:\n    pass\nimport os\n"
        for settings in ("[tool.ruff]\nfix = true\n", "[tool.ruff]\nfix-only = true\n"):
            with self.subTest(settings=settings):
                (self.root / "pyproject.toml").write_text(self.config + settings, encoding="utf-8")
                path = self.root / "tools/bad.py"
                path.write_text(source, encoding="utf-8")
                result = self.run_checker("ruff", "check")
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("E722", result.stdout)
                self.assertEqual(path.read_text(encoding="utf-8"), source)
                fixed = self.run_checker("ruff", "check", "--fix")
                self.assertEqual(fixed.returncode, 1, fixed.stdout)
                self.assertIn("E722", fixed.stdout)

    def test_narrowing_settings_cannot_hide_explicit_python_paths(self) -> None:
        for settings in (
            '[tool.ruff]\ninclude = ["*.pyi"]\n',
            '[tool.ruff]\nextend-include = ["*.pyi"]\n',
            '[tool.ruff.format]\nexclude = ["tools/**"]\n',
            '[tool.ruff.lint]\nexclude = ["tools/**"]\n',
            '[tool.ty.src]\ninclude = ["elsewhere/**"]\n',
            '[tool.ty.src]\nexclude = ["tools/**"]\n',
        ):
            with self.subTest(settings=settings):
                (self.root / "pyproject.toml").write_text(self.config + settings, encoding="utf-8")
                self.assert_bad_file_is_checked("tools/bad.py")

    def test_ty_overrides_cannot_disable_rules(self) -> None:
        (self.root / "pyproject.toml").write_text(
            self.config + '[[tool.ty.overrides]]\ninclude = ["tools/**"]\n'
            '[tool.ty.overrides.rules]\ninvalid-assignment = "ignore"\n',
            encoding="utf-8",
        )
        result = self.run_checker("ty", "check", "--error-on-warning")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("ty rule overrides must retain default rules", result.stdout)

    def test_git_inventory_omits_only_ignored_untracked_fixed_and_bound_paths(self) -> None:
        (self.root / ".gitignore").write_text("ignored/\n", encoding="utf-8")
        for relative in ("ignored/bad.py", "sender/bad.py", "bound.py", "kept.py"):
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        self.assertEqual(
            python_check.eligible_python_files(self.root, ["bound.py"]),
            ["kept.py", "tools/python_check.py"],
        )

    def test_fix_refuses_symlink_to_bound_or_external_bytes(self) -> None:
        protected = self.root / "bound.py"
        protected.write_text('import os\nvalue:int = "bad"\n', encoding="utf-8")
        original = protected.read_bytes()
        (self.root / "alias.py").symlink_to(protected)
        (self.root / "pyproject.toml").write_text(
            '[tool.codecheck-python]\nbound-exclusions = ["bound.py"]\n', encoding="utf-8"
        )
        for arguments in (("ruff", "check", "--fix"), ("ruff", "format")):
            with self.subTest(arguments=arguments):
                result = self.run_checker(*arguments)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("Refusing to fix symlinked Python path", result.stdout)
                self.assertEqual(protected.read_bytes(), original)
        (self.root / "alias.py").unlink()
        with tempfile.TemporaryDirectory() as external:
            target = Path(external) / "outside.py"
            target.write_bytes(original)
            (self.root / "alias.py").symlink_to(target)
            for arguments in (("ruff", "check", "--fix"), ("ruff", "format")):
                result = self.run_checker(*arguments)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertEqual(target.read_bytes(), original)

    def test_fix_refuses_hard_link_to_bound_bytes(self) -> None:
        protected = self.root / "bound.py"
        protected.write_text('import os\nvalue:int = "bad"\n', encoding="utf-8")
        original = protected.read_bytes()
        (self.root / "alias.py").hardlink_to(protected)
        (self.root / "pyproject.toml").write_text(
            '[tool.codecheck-python]\nbound-exclusions = ["bound.py"]\n', encoding="utf-8"
        )
        for arguments in (("ruff", "check", "--fix"), ("ruff", "format")):
            with self.subTest(arguments=arguments):
                result = self.run_checker(*arguments)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("Refusing to fix hard-linked Python path", result.stdout)
                self.assertEqual(protected.read_bytes(), original)
                self.assertEqual((self.root / "alias.py").read_bytes(), original)

    def test_tool_environment_cannot_redirect_output_outside_repository(self) -> None:
        with tempfile.TemporaryDirectory() as external:
            outside = Path(external) / "diagnostics.txt"
            outside.write_bytes(b"preserve outside bytes\n")
            for variable in ("RUFF_OUTPUT_FILE", "TY_OUTPUT_FILE"):
                for arguments in (("ruff", "check"), ("ty", "check")):
                    with self.subTest(variable=variable, arguments=arguments):
                        with patch.dict(os.environ, {variable: str(outside)}):
                            result = self.run_checker(*arguments)
                        self.assertEqual(result.returncode, 2, result.stdout)
                        self.assertIn("environment overrides", result.stdout)
                        self.assertEqual(outside.read_bytes(), b"preserve outside bytes\n")

    def test_fixed_exclusions_apply_only_to_exact_root_trees(self) -> None:
        nested = {
            f"src/activity_tracker_portal/{name}/x.py" for name in python_check.FIXED_EXCLUSIONS
        }
        for name in nested | {f"{name}/x.py" for name in python_check.FIXED_EXCLUSIONS}:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("answer: int = 1\n", encoding="utf-8")
        expected = nested | {"tools/python_check.py"}
        self.assertEqual(set(python_check.eligible_python_files(self.root, [])), expected)
        assert_checker_coverage(self, self.root, expected)

    def test_read_only_symlinks_check_only_eligible_real_target_once(self) -> None:
        (self.root / "kept.py").write_text("value: int = 1\n", encoding="utf-8")
        (self.root / "alias.py").symlink_to("kept.py")
        (self.root / "outside.py").symlink_to("/no-such-python-target.py")
        self.assertEqual(
            python_check.checker_python_files(self.root, [], mutating=False),
            ["kept.py", "tools/python_check.py"],
        )
        result = self.run_checker("ruff", "check", "--show-files")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(result.stdout.count(str(self.root / "kept.py")), 1)
        self.assertNotIn(str(self.root / "alias.py"), result.stdout)

    def test_competing_ty_policies_cannot_disable_effective_rules(self) -> None:
        (self.root / "sample.py").write_text('value: int = "bad"\n', encoding="utf-8")
        baseline = self.run_checker("ty", "check", "--error-on-warning")
        self.assertEqual(baseline.returncode, 1, baseline.stdout)
        self.assertIn("invalid-assignment", baseline.stdout)
        for relative in ("ty.toml", ".ty.toml", "tools/ty.toml", "tools/.ty.toml"):
            with self.subTest(relative=relative):
                config = self.root / relative
                config.write_text('[rules]\ninvalid-assignment = "ignore"\n', encoding="utf-8")
                try:
                    result = self.run_checker("ty", "check", "--error-on-warning")
                    self.assertEqual(result.returncode, 2, result.stdout)
                    self.assertIn("Competing ty configuration", result.stdout)
                finally:
                    config.unlink()

    def test_user_and_environment_ty_policies_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as user:
            home = Path(user)
            for directory in (
                home / ".config/ty",
                home / "Library/Application Support/ty",
                home / "xdg/ty",
                home / "appdata/ty",
            ):
                directory.mkdir(parents=True)
                config = directory / "ty.toml"
                config.write_text('[rules]\ninvalid-assignment = "ignore"\n', encoding="utf-8")
                try:
                    with patch.dict(
                        os.environ,
                        {
                            "HOME": user,
                            "XDG_CONFIG_HOME": str(home / "xdg"),
                            "APPDATA": str(home / "appdata"),
                        },
                    ):
                        result = self.run_checker("ty", "check")
                    self.assertEqual(result.returncode, 2, result.stdout)
                    self.assertIn("Competing user-level ty configuration", result.stdout)
                finally:
                    config.unlink()
            with patch.dict(os.environ, {"TY_CONFIG_FILE": str(home / "override.toml")}):
                result = self.run_checker("ty", "check")
            self.assertEqual(result.returncode, 2, result.stdout)
            self.assertIn("Competing ty environment overrides: TY_CONFIG_FILE", result.stdout)

    def test_governance_coverage_handles_newlines_in_python_names(self) -> None:
        (self.root / "file\nwith linefeed.py").write_text("answer: int = 1\n", encoding="utf-8")
        assert_checker_coverage(
            self, self.root, {"tools/python_check.py", "file\nwith linefeed.py"}
        )
