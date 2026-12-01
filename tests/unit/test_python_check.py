"""Exercise Git-driven checker coverage against exclusion and configuration attacks."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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
