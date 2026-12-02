"""Exercise Sender source discovery, config isolation and frozen-file alias guards."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.governance.test_sender_lint_exclusions import assert_sender_coverage, run_checker
from tools import sender_check

ROOT = Path(__file__).resolve().parents[2]


class SenderCheckTest(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        subprocess.run(["git", "init", "--quiet", str(self.root)], check=True)
        (self.root / "tools").mkdir()
        shutil.copyfile(sender_check.__file__, self.root / "tools/sender_check.py")
        (self.root / "sender/app").mkdir(parents=True)
        for name in (".oxlintrc.json", ".oxfmtrc.json"):
            shutil.copyfile(ROOT / "sender" / name, self.root / "sender" / name)
        (self.root / "sender/node_modules").symlink_to(
            ROOT / "sender/node_modules", target_is_directory=True
        )
        self.bound = self.root / "sender/app/bound.ts"
        self.bound.write_text("const unused=1\n", encoding="utf-8")
        (self.root / "sender/codecheck-bound-exclusions.json").write_text(
            json.dumps(["sender/app/bound.ts"]), encoding="utf-8"
        )

    def bad_source(self, name: str = "sender/app/bad.ts") -> Path:
        source = self.root / name
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text("const value=1;console.log(value==NaN)\n", encoding="utf-8")
        return source

    def assert_bad_source_checked(self, name: str) -> None:
        source = self.bad_source(name)
        original = source.read_bytes()
        for tool, arguments in (("oxlint", []), ("oxfmt", ["--check"])):
            with self.subTest(tool=tool, path=name):
                checked = run_checker(self.root, tool, *arguments)
                self.assertEqual(checked.returncode, 1, checked.stdout)
                self.assertIn(name, checked.stdout)
                self.assertEqual(source.read_bytes(), original)
                self.assertEqual(self.bound.read_text(), "const unused=1\n")
        assert_sender_coverage(self, self.root, {name})

    def test_all_source_extensions_are_checked(self) -> None:
        for extension in sender_check.EXTENSIONS:
            with self.subTest(extension=extension):
                name = "sender/app/bad" + extension
                self.assert_bad_source_checked(name)
                (self.root / name).unlink()

    def test_nested_configs_and_ignore_files_cannot_hide_source(self) -> None:
        app = self.root / "sender/app"
        (app / ".oxlintrc.json").write_text('{"categories":{"correctness":"off"}}')
        (app / ".oxfmtrc.json").write_text('{"ignorePatterns":["**/*"]}')
        for name in (".eslintignore", ".prettierignore"):
            (self.root / name).write_text("**/*\n")
            (app / name).write_text("**/*\n")
        self.assert_bad_source_checked("sender/app/bad.ts")

    def test_tracked_source_stays_checked_when_gitignored(self) -> None:
        name = "sender/app/ignored/bad.ts"
        self.bad_source(name)
        (self.root / ".gitignore").write_text("ignored/\n")
        subprocess.run(["git", "-C", str(self.root), "add", "--force", name], check=True)
        self.assert_bad_source_checked(name)

    def test_newline_filename_stays_checked(self) -> None:
        self.assert_bad_source_checked("sender/app/line\nbreak.ts")

    def test_discovery_excludes_only_generated_directories_and_exact_bound_paths(self) -> None:
        kept = {
            "sender/other.js",
            "sender/app/bound.ts.extra.ts",
            "sender/protocol/src/index.ts",
            "sender/app/src/android/platform-name.ts",
            "sender/app/src/ios/platform-name.ts",
            "sender/app/src/build/authored.ts",
        }
        generated = {f"{directory}/out.ts" for directory in sender_check.GENERATED_ROOTS} | {
            "sender/app/modules/example/android/build/generated/out.ts",
            "sender/app/modules/example/ios/build/generated/out.ts",
        }
        for name in kept | generated:
            # node_modules is shared tool installation, never write into it.
            if "/node_modules/" not in name:
                self.bad_source(name)
        self.assertEqual(
            set(sender_check.eligible_sender_files(self.root, ["sender/app/bound.ts"])), kept
        )

    def test_fix_rejects_file_and_parent_symlinks_and_hard_links(self) -> None:
        alias = self.root / "sender/app/alias.ts"
        for kind in ("file", "parent", "hard"):
            with self.subTest(kind=kind):
                if kind == "file":
                    alias.symlink_to(self.bound)
                elif kind == "parent":
                    linked = self.root / "sender/linked"
                    linked.mkdir()
                    (linked / "bound.ts").write_bytes(self.bound.read_bytes())
                    subprocess.run(
                        ["git", "-C", str(self.root), "add", "sender/linked/bound.ts"], check=True
                    )
                    (linked / "bound.ts").unlink()
                    linked.rmdir()
                    linked.symlink_to(self.root / "sender/app", target_is_directory=True)
                else:
                    os.link(self.bound, alias)
                try:
                    for tool, arguments in (("oxlint", ["--fix"]), ("oxfmt", [])):
                        result = run_checker(self.root, tool, *arguments)
                        self.assertEqual(result.returncode, 2, result.stdout)
                        self.assertIn("Refusing to fix", result.stdout)
                        self.assertEqual(self.bound.read_text(), "const unused=1\n")
                finally:
                    (self.root / "sender/linked" if kind == "parent" else alias).unlink()
                    if kind == "parent":
                        subprocess.run(
                            [
                                "git",
                                "-C",
                                str(self.root),
                                "rm",
                                "--cached",
                                "--quiet",
                                "sender/linked/bound.ts",
                            ],
                            check=True,
                        )

    def test_read_only_alias_cannot_reach_bound_or_external_source(self) -> None:
        alias = self.root / "sender/app/alias.ts"
        alias.symlink_to(self.bound)
        result = run_checker(self.root, "oxlint")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("Ineligible Sender target", result.stdout)

    def test_empty_inventory_does_not_fall_back_to_directory_discovery(self) -> None:
        for tool, arguments in (("oxlint", []), ("oxfmt", ["--check"]), ("oxfmt", [])):
            result = run_checker(self.root, tool, *arguments)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual(result.stdout, "")
            self.assertEqual(self.bound.read_text(), "const unused=1\n")

    def test_environment_overrides_are_rejected(self) -> None:
        from unittest.mock import patch

        for name in ("OXLINT_CONFIG", "OXFMT_CONFIG"):
            with self.subTest(variable=name), patch.dict(os.environ, {name: "other.json"}):
                result = run_checker(self.root, "oxlint")
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("Competing Oxc environment overrides", result.stdout)

    def compiler_project(self, inherited_options: dict[str, object] | None = None) -> None:
        shutil.copyfile(ROOT / "sender/tsconfig.json", self.root / "sender/tsconfig.json")
        (self.root / "sender/app/tsconfig.json").write_text(
            json.dumps(
                {
                    "compilerOptions": {
                        "types": ["node"],
                        "lib": ["esnext", "dom"],
                        **(inherited_options or {}),
                    }
                }
            )
        )
        (self.root / "sender/scripts").mkdir()
        shutil.copyfile(
            ROOT / "sender/scripts/check-declarations.cjs",
            self.root / "sender/scripts/check-declarations.cjs",
        )

        shutil.copyfile(ROOT / "sender/package.json", self.root / "sender/package.json")
        # Snapshot the clean fixture before introducing inherited configuration drift.
        effective = subprocess.run(
            [
                str(self.root / "sender/node_modules/.bin/tsc"),
                "--project",
                str(self.root / "sender/tsconfig.json"),
                "--noCheck",
                "false",
                "--noEmit",
                "true",
                *(
                    flag
                    for option in sender_check.STRICT_OPTIONS
                    for flag in (f"--{option}", "true")
                ),
                "--showConfig",
            ],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
        )
        (self.root / "sender/tsconfig.effective.json").write_text(
            json.dumps(json.loads(effective.stdout)["compilerOptions"], indent=2, sort_keys=True)
            + "\n"
        )

    def typecheck_entries(self) -> list[subprocess.CompletedProcess[str]]:
        return [
            run_checker(self.root, "tsc"),
            subprocess.run(
                ["npm", "run", "typecheck", "--prefix", "sender"],
                cwd=self.root,
                check=False,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            ),
        ]

    def test_relaxed_variance_cannot_hide_ts_or_declaration_errors(self) -> None:
        self.compiler_project({"strictFunctionTypes": False})
        for extension, body, diagnostic in (
            (
                ".ts",
                "const onlyStrings = (value: string): number => value.length;\n"
                "export const callback: (value: string | number) => number = onlyStrings;\n",
                "TS2322",
            ),
            (
                ".d.ts",
                "type Callback<T extends (value: string | number) => number> = T;\n"
                "export type Invalid = Callback<(value: string) => number>;\n",
                "TS2344",
            ),
        ):
            source = self.bad_source("sender/app/src/variance" + extension)
            source.write_text(body)
            for checked in self.typecheck_entries():
                with self.subTest(extension=extension, command=checked.args):
                    self.assertNotEqual(checked.returncode, 0, checked.stdout)
                    self.assertIn(diagnostic, checked.stdout)
            source.unlink()

    def test_compiler_files_must_match_git_inventory(self) -> None:
        self.compiler_project()
        self.bad_source("sender/uncovered.ts").write_text("export const value = 1;\n")
        for checked in self.typecheck_entries():
            with self.subTest(command=checked.args):
                self.assertNotEqual(checked.returncode, 0, checked.stdout)
                self.assertIn("Sender compiler files differ from Git inventory", checked.stdout)
                self.assertIn("sender/uncovered.ts", checked.stdout)

    def test_any_effective_option_drift_fails_both_entry_points(self) -> None:
        self.compiler_project({"erasableSyntaxOnly": True})
        config_path = self.root / "sender/app/tsconfig.json"
        baseline = config_path.read_text()
        for option, value, body in (
            ("erasableSyntaxOnly", False, "export enum State { Pending }\n"),
            (
                "lib",
                ["esnext", "dom", "dom.iterable"],
                "export const entries = new FormData().entries();\n",
            ),
            ("types", ["node", "react"], "export const value = 1;\n"),
        ):
            source = self.bad_source("sender/app/src/config-drift.ts")
            source.write_text(body)
            config = json.loads(baseline)
            config["compilerOptions"][option] = value
            config_path.write_text(json.dumps(config))
            for checked in self.typecheck_entries():
                with self.subTest(option=option, command=checked.args):
                    self.assertNotEqual(checked.returncode, 0, checked.stdout)
                    self.assertIn("Sender compiler options differ from snapshot", checked.stdout)
                    self.assertIn(option, checked.stdout)
            config_path.write_text(baseline)
            source.unlink()

    def test_semantic_error_fails_even_with_inherited_no_check(self) -> None:
        self.compiler_project({"noCheck": True, "noEmit": False})
        # Remove the local setting too, so this actually exercises inherited noCheck.
        config_path = self.root / "sender/tsconfig.json"
        config = json.loads(config_path.read_text())
        del config["compilerOptions"]["noCheck"]
        del config["compilerOptions"]["noEmit"]
        config_path.write_text(json.dumps(config))
        source = self.bad_source("sender/app/src/semantic-error.ts")
        source.write_text('export const value: number = "wrong";\n')
        checked = run_checker(self.root, "tsc", "--noCheck", "true", "--noEmit", "false")
        self.assertNotEqual(checked.returncode, 0, checked.stdout)
        self.assertIn("TS2322", checked.stdout)
        effective, _ = json.JSONDecoder().raw_decode(checked.stdout)
        self.assertFalse(effective["compilerOptions"]["noCheck"])
        self.assertTrue(effective["compilerOptions"]["noEmit"])
        self.assertFalse(source.with_suffix(".js").exists())

    def test_inherited_config_cannot_relax_strict_options(self) -> None:
        relaxed: dict[str, object] = {
            "strictFunctionTypes": False,
            "strictNullChecks": False,
            "noImplicitAny": False,
            "useUnknownInCatchVariables": False,
        }
        self.compiler_project(relaxed)
        source = self.bad_source("sender/app/src/variance.ts")
        source.write_text(
            "const onlyStrings = (value: string): number => value.length;\n"
            "export const callback: (value: string | number) => number = onlyStrings;\n"
        )
        checked = run_checker(self.root, "tsc", "--strictFunctionTypes", "false")
        self.assertNotEqual(checked.returncode, 0, checked.stdout)
        self.assertIn("TS2322", checked.stdout)
        effective, _ = json.JSONDecoder().raw_decode(checked.stdout)
        for option in relaxed:
            self.assertIs(effective["compilerOptions"][option], True, option)

    def test_authored_platform_directory_is_checked_by_all_tools(self) -> None:
        name = "sender/app/src/android/platform-name.ts"
        self.assert_bad_source_checked(name)
        self.compiler_project()
        source = self.root / name
        source.write_text('export const platform: number = "android";\n')
        checked = run_checker(self.root, "tsc")
        self.assertNotEqual(checked.returncode, 0, checked.stdout)
        self.assertIn("TS2322", checked.stdout)
        self.assertIn("platform-name.ts", checked.stdout)

    def test_project_declaration_body_is_checked(self) -> None:
        self.compiler_project({"skipLibCheck": True})
        source = self.bad_source("sender/app/src/bridge-contract.d.ts")
        source.write_text("export declare const bridge: MissingBridgeContract;\n")
        checked = run_checker(self.root, "tsc")
        self.assertNotEqual(checked.returncode, 0, checked.stdout)
        self.assertIn("TS2304", checked.stdout)
        self.assertIn("bridge-contract.d.ts", checked.stdout)
        source.write_text("export declare const bridge: string;\n")
        checked = run_checker(self.root, "tsc")
        self.assertEqual(checked.returncode, 0, checked.stdout)
