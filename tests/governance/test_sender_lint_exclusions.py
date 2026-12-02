"""Frozen Sender bytes are exempt; every unbound Git-visible source stays checked."""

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
EXTENSIONS = {".ts", ".tsx", ".js", ".cjs", ".mjs"}
GENERATED_ROOTS = {
    "sender/.cache",
    "sender/build",
    "sender/dist",
    "sender/app/android",
    "sender/app/ios",
    "sender/app/build",
    "sender/app/dist",
    "sender/app/.expo",
    "sender/protocol/build",
    "sender/protocol/dist",
}


def is_generated(name: str) -> bool:
    parts = Path(name).parts
    return (
        "node_modules" in parts[1:-1]
        or any(name.startswith(directory + "/") for directory in GENERATED_ROOTS)
        or (
            parts[:3] == ("sender", "app", "modules")
            and parts[4:6] in (("android", "build"), ("ios", "build"))
        )
    )


def git_sources(root: Path) -> set[str]:
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        check=True,
        stdout=subprocess.PIPE,
    )
    return {
        name
        for raw in result.stdout.split(b"\0")
        if raw
        and (name := os.fsdecode(raw)).startswith("sender/")
        and Path(name).suffix in EXTENSIONS
        and not is_generated(name)
    }


def run_checker(root: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "tools/sender_check.py", *arguments],
        cwd=root,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def assert_sender_coverage(test: unittest.TestCase, root: Path, expected: set[str]) -> None:
    """Read actual lint listings and formatter counts, not just adapter output."""
    listed = run_checker(root, "oxlint", "--debug", "files")
    test.assertEqual(listed.returncode, 0, listed.stdout)
    # Filenames may contain newlines: remove complete known records first.
    output = listed.stdout
    for name in expected:
        test.assertIn(name + "\n", output, listed.stdout)
        output = output.replace(name + "\n", "", 1)
    test.assertEqual(output, "", listed.stdout)
    formatted = run_checker(root, "oxfmt", "--check")
    test.assertIn(formatted.returncode, (0, 1), formatted.stdout)
    count = re.search(r" on (\d+) files? ", formatted.stdout)
    test.assertIsNotNone(count, formatted.stdout)
    assert count is not None
    test.assertEqual(int(count[1]), len(expected), formatted.stdout)


class SenderLintExclusionsTest(unittest.TestCase):
    def test_exclusions_are_exactly_the_existing_bound_sender_paths(self) -> None:
        exemptions = json.loads((ROOT / "sender/codecheck-bound-exclusions.json").read_text())
        self.assertEqual(len(exemptions), len(set(exemptions)), "Duplicate bound exemption")
        state = json.loads((ROOT / ".vouch/state.json").read_text())
        bound = set()
        for unit in state["units"]:
            if digest := unit["acceptance_pack_digest"]:
                pack = json.loads((ROOT / ".vouch/objects/sha256" / digest).read_text())
                bound.update(entry["path"] for entry in pack["entries"])
        self.assertLessEqual(set(exemptions), bound, "Only bound paths may be exempt")
        self.assertEqual(
            {name for name in exemptions if Path(name).suffix in EXTENSIONS},
            {
                name
                for name in bound
                if name.startswith("sender/") and Path(name).suffix in EXTENSIONS
            },
        )
        for name in exemptions:
            with self.subTest(path=name):
                self.assertFalse(Path(name).is_absolute())
                self.assertNotIn("..", Path(name).parts)
                self.assertTrue((ROOT / name).is_file())

    def test_effective_checker_coverage_matches_git_inventory(self) -> None:
        exemptions = json.loads((ROOT / "sender/codecheck-bound-exclusions.json").read_text())
        expected = git_sources(ROOT) - set(exemptions)
        self.assertTrue(expected)
        assert_sender_coverage(self, ROOT, expected)
        listed = run_checker(ROOT, "tsc", "--listFilesOnly")
        self.assertEqual(listed.returncode, 0, listed.stdout)
        actual = {
            name.relative_to(ROOT).as_posix()
            for line in listed.stdout.splitlines()
            if (name := Path(line)).is_absolute()
            and name.is_relative_to(ROOT / "sender")
            and name.suffix in EXTENSIONS
            and not is_generated(name.relative_to(ROOT).as_posix())
        }
        # Preserve the old app test coverage; the protocol's frozen test was
        # never in the Expo project and uses a different Node-only type context.
        previous_bound = {name for name in exemptions if name.startswith("sender/app/")}
        self.assertEqual(actual, expected | previous_bound, listed.stdout)

    def test_policies_cannot_narrow_source_or_enable_type_aware_lint(self) -> None:
        lint = json.loads((ROOT / "sender/.oxlintrc.json").read_text())
        fmt = json.loads((ROOT / "sender/.oxfmtrc.json").read_text())
        for policy in (lint, fmt):
            for name in ("ignorePatterns", "overrides", "extends", "jsPlugins"):
                self.assertNotIn(name, policy)
        self.assertEqual(lint["categories"], {"correctness": "error", "suspicious": "error"})
        self.assertEqual(set(lint["plugins"]), {"typescript", "unicorn", "import", "react", "oxc"})
        self.assertEqual(lint["rules"]["react/react-in-jsx-scope"], "off")
        self.assertTrue(
            all(
                level == "error"
                for rule, level in lint["rules"].items()
                if rule != "react/react-in-jsx-scope"
            )
        )
        self.assertFalse(lint.get("options", {}).get("typeAware", False))
        tsconfig = json.loads((ROOT / "sender/tsconfig.json").read_text())
        self.assertEqual(
            set(tsconfig["exclude"]),
            {"**/node_modules/**", "app/modules/*/android/build/**", "app/modules/*/ios/build/**"}
            | {name.removeprefix("sender/") + "/**" for name in GENERATED_ROOTS},
        )
        self.assertFalse(tsconfig["compilerOptions"]["noCheck"])
        self.assertTrue(tsconfig["compilerOptions"]["noEmit"])
        self.assertTrue(tsconfig["compilerOptions"]["checkJs"])
        self.assertTrue(tsconfig["compilerOptions"]["strict"])
        app = json.loads((ROOT / "sender/app/package.json").read_text())
        workspace = json.loads((ROOT / "sender/package.json").read_text())
        self.assertEqual(app["devDependencies"]["typescript"], "5.9.3")
        self.assertEqual(workspace["devDependencies"], {"oxfmt": "0.81.0", "oxlint": "1.96.0"})

    def test_pipelines_use_shared_adapter_and_ci_installs_the_toolchain(self) -> None:
        manifest = tomllib.loads((ROOT / ".codecheck.toml").read_text())
        expected = {
            "fix": [["oxlint", "--fix"], ["oxfmt"]],
            "check-fast": [["oxfmt", "--check"], ["oxlint"], ["tsc"]],
        }
        for pipeline, commands in expected.items():
            actual = [
                step["command"]
                for step in manifest["pipelines"][pipeline]["steps"]
                if "tools/python_check.py" not in step["command"]
            ]
            self.assertEqual(
                actual, [["python", "tools/sender_check.py", *args] for args in commands]
            )
        workspace = json.loads((ROOT / "sender/package.json").read_text())
        self.assertEqual(workspace["scripts"]["typecheck"], "python3 ../tools/sender_check.py tsc")
        snapshot = ROOT / "sender/tsconfig.effective.json"
        self.assertEqual(
            snapshot.read_text(),
            json.dumps(json.loads(snapshot.read_text()), indent=2, sort_keys=True) + "\n",
        )
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        python_job = workflow.split("  sender:\n", 1)[0]
        self.assertLess(
            python_job.index("npm ci --prefix sender"), python_job.index("codecheck check")
        )
