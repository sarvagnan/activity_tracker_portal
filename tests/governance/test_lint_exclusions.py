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


def assert_checker_coverage(test: unittest.TestCase, root: Path, expected: set[str]) -> None:
    """Use actual tool listings, with single-file probes for multiline names."""
    probes = (
        (["ruff", "check", "--show-files"], None),
        (["ruff", "format", "--check", "--verbose"], r"format_path; path=(.*)"),
        (["ty", "check", "--error-on-warning", "-vv", "--no-progress"], r"Checking file '(.*)'"),
    )
    special = {name for name in expected if "\n" in str(root / name)}
    for arguments, pattern in probes:
        with test.subTest(checker=arguments[:2]):

            def run(probe: str | None = None, arguments: list[str] = arguments) -> str:
                selection = ["--codecheck-file", probe] if probe is not None else []
                completed = subprocess.run(
                    [
                        sys.executable,
                        "tools/python_check.py",
                        arguments[0],
                        *selection,
                        *arguments[1:],
                        "--color",
                        "never",
                    ],
                    cwd=root,
                    check=False,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                )
                output = os.fsdecode(completed.stdout)
                test.assertIn(completed.returncode, (0, 1), output)
                return output

            output = run()
            for name in special:
                absolute = str(root / name)
                # A single-file invocation disambiguates legal embedded newlines.
                record = (
                    f"format_path; path={absolute}\n"
                    if arguments[0:2] == ["ruff", "format"]
                    else f"Checking file '{absolute}'"
                    if arguments[0] == "ty"
                    else absolute + "\n"
                )
                single = run(name)
                if pattern is None:
                    test.assertEqual(single, record)
                else:
                    test.assertIn(record, single)
                test.assertIn(record, output)
                output = output.replace(record, "")
            names = re.findall(pattern, output) if pattern else output.split("\n")
            actual = {
                Path(name).relative_to(root).as_posix() for name in names if name.endswith(".py")
            }
            test.assertEqual(actual | special, expected, output)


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
            and not any(
                os.fsdecode(path) == fixed or os.fsdecode(path).startswith(fixed + "/")
                for fixed in FIXED_EXCLUSIONS
            )
            and os.fsdecode(path) not in exemptions
        }
        # Read-only checks canonicalize aliases, omitting ineligible targets.
        expected = {
            target.relative_to(ROOT).as_posix()
            for name in expected
            if (target := (ROOT / name).resolve()).is_relative_to(ROOT)
            and target.is_file()
            and target.relative_to(ROOT).as_posix() in expected
        }
        assert_checker_coverage(self, ROOT, expected)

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
            actual = [
                step["command"]
                for step in manifest["pipelines"][pipeline]["steps"]
                if "tools/python_check.py" in step["command"]
            ]
            self.assertEqual(
                actual, [["python", "tools/python_check.py", *args] for args in commands]
            )
