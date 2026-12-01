"""Bound acceptance bytes are the only temporary Python check exemptions."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXED_EXCLUSIONS = {".venv", "node_modules", "sender", ".vouch", "vouch.lock", ".codecheck-results"}


class LintExclusionsTest(unittest.TestCase):
    def test_exemptions_are_existing_unique_bound_python_paths(self) -> None:
        config = tomllib.loads((ROOT / "pyproject.toml").read_text())
        exclusions = config["tool"]["codecheck-python"]["bound-exclusions"]
        self.assertEqual(len(exclusions), len(set(exclusions)), "Duplicate bound exemption")
        state = json.loads((ROOT / ".vouch/state.json").read_text())
        bound = set()
        for unit in state["units"]:
            digest = unit["acceptance_pack_digest"]
            if not digest:
                continue
            pack = json.loads((ROOT / ".vouch/objects/sha256" / digest).read_text())
            bound.update(entry["path"] for entry in pack["entries"])
        for path in exclusions:
            with self.subTest(path=path):
                self.assertIn(path, bound, "Unbound file must pass Python checks")
                self.assertTrue(path.endswith(".py"))
                self.assertFalse(Path(path).is_absolute())
                self.assertNotIn("..", Path(path).parts)
                self.assertTrue((ROOT / path).is_file())

    def test_native_tool_exclusions_cannot_hide_unbound_source(self) -> None:
        config = tomllib.loads((ROOT / "pyproject.toml").read_text())
        ruff = config["tool"]["ruff"]
        ty = config["tool"]["ty"]
        self.assertEqual(set(ruff["exclude"]), FIXED_EXCLUSIONS)
        self.assertEqual(set(ty["src"]["exclude"]), FIXED_EXCLUSIONS)
        self.assertNotIn("extend-exclude", ruff)
        self.assertNotIn("exclude", ruff.get("lint", {}))
        self.assertNotIn("exclude", ruff.get("format", {}))
        self.assertNotIn("include", ty["src"])
        for policy in [ty, *ty.get("overrides", [])]:
            self.assertTrue(
                all(level == "error" for level in policy.get("rules", {}).values()),
                "ty rules must retain defaults or become errors, including per-file overrides",
            )
        for key in ("include", "extend-include"):
            self.assertNotIn(key, ruff, "Ruff must retain default Python discovery")
            self.assertNotIn(key, ruff.get("lint", {}))
            self.assertNotIn(key, ruff.get("format", {}))

    def test_effective_checker_coverage_matches_git_inventory(self) -> None:
        config = tomllib.loads((ROOT / "pyproject.toml").read_text())
        exemptions = config["tool"]["codecheck-python"]["bound-exclusions"]
        listed = subprocess.run(
            [
                "git",
                "-C",
                str(ROOT),
                "ls-files",
                "-z",
                "--cached",
                "--others",
                "--exclude-standard",
            ],
            check=True,
            stdout=subprocess.PIPE,
        )
        expected = {
            os.fsdecode(path)
            for path in listed.stdout.split(b"\0")
            if path.endswith(b".py")
            and not FIXED_EXCLUSIONS.intersection(Path(os.fsdecode(path)).parts)
            and os.fsdecode(path) not in exemptions
        }
        probes = (
            (["ruff", "check", "--show-files"], None),
            (["ruff", "format", "--check", "--verbose"], r"format_path; path=(.*)"),
            (
                ["ty", "check", "--error-on-warning", "-vv", "--no-progress"],
                r"Checking file '(.*)'",
            ),
        )
        for arguments, pattern in probes:
            with self.subTest(checker=arguments[:2]):
                completed = subprocess.run(
                    [sys.executable, "tools/python_check.py", *arguments, "--color", "never"],
                    cwd=ROOT,
                    check=False,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
                self.assertIn(completed.returncode, (0, 1), completed.stdout)
                names = (
                    re.findall(pattern, completed.stdout)
                    if pattern
                    else completed.stdout.splitlines()
                )
                # Ruff also reports TOML files; this gate is specifically for Python.
                actual = {
                    Path(name).relative_to(ROOT).as_posix()
                    for name in names
                    if name.endswith(".py")
                }
                self.assertEqual(actual, expected, completed.stdout)

    def test_pipelines_use_the_shared_exclusion_adapter(self) -> None:
        manifest = tomllib.loads((ROOT / ".codecheck.toml").read_text())
        expected = {
            "fix": [["ruff", "check", "--fix"], ["ruff", "format"]],
            "check-fast": [
                ["ruff", "format", "--check"],
                ["ruff", "check"],
                ["ty", "check", "--error-on-warning"],
            ],
        }
        for pipeline, commands in expected.items():
            actual = [step["command"] for step in manifest["pipelines"][pipeline]["steps"]]
            self.assertEqual(
                actual, [["python", "tools/python_check.py", *args] for args in commands]
            )
